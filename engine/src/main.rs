use std::collections::{BTreeMap, HashMap};
use std::io::{self, BufRead, Write};
use dan_core::{parse_mania_beatmap, vibro_sections::{prepare_vibro_chart, conservative_vibro_accuracy}};
use leoblack_ett::{analyze_etterna_from_parsed, EttOptions, OsuFileParser, DISPLAY_SKILLSET_ORDER, EttVersion};
use serde::Deserialize;
use serde_json::{json, Value};

const VERSION: &str = "0.72.3";
const CAP: f64 = 0.965;
const BASE: f64 = 0.93;
const MAX_GOAL: f64 = 0.9975;
const MAX_SLOPE: f64 = 1.2;

#[derive(Deserialize)]
struct Request {
    notes: Vec<(u8, i64, Option<i64>)>,
    rate: f64,
    goals: Vec<f64>,
}

// Synthetic osu text is an in-memory transport, not a converted game file.
// OD and BPM placeholders do not enter the 4K native head-only SSR solver.
fn osu_text(notes: &[(u8, i64, Option<i64>)]) -> Result<String, String> {
    if notes.is_empty() { return Err("empty chart".into()); }
    let mut ordered = notes.to_vec();
    ordered.sort_by_key(|n| (n.1, n.0, n.2));
    let first = ordered[0].1;
    let shift = if first < 0 { first.checked_neg().ok_or("time overflow")? } else { 0 };
    let mut text = String::from("osu file format v14\n\n[General]\nMode:3\n\n[Metadata]\nTitle:Tracker\nArtist:Tracker\nVersion:4K\n\n[Difficulty]\nCircleSize:4\nOverallDifficulty:9\n\n[TimingPoints]\n0,500,4,2,0,100,1,0\n\n[HitObjects]\n");
    for (col, start, end) in ordered {
        if col >= 4 {
            return Err(format!("invalid 4K column {col} at {start} ms"));
        }
        if end.is_some_and(|t| t < start) {
            return Err(format!("hold tail precedes head in column {col}: {start} -> {end:?} ms"));
        }
        let x = 64 + 128 * u32::from(col);
        let head = start.checked_add(shift).ok_or("time overflow")?;
        // A collapsed hold still contributes its head, as a tap.
        if let Some(tail) = end.filter(|&t| t > start) {
            let tail = tail.checked_add(shift).ok_or("time overflow")?;
            text.push_str(&format!("{x},192,{head},128,0,{tail}:0:0:0:0:\n"));
        } else {
            text.push_str(&format!("{x},192,{head},1,0,0:0:0:0:\n"));
        }
    }
    Ok(text)
}

fn at_goal(parsed: &OsuFileParser, rate: f64, goal: f64) -> Result<[f64; 8], String> {
    let opts = EttOptions {
        music_rate: rate, score_goal: goal, key_override: Some(4.0),
        etterna_version: Some(VERSION.into()), ln_tail_taps: false,
        ..Default::default()
    };
    let result = analyze_etterna_from_parsed(parsed.clone(), &opts).map_err(|e| e.to_string())?;
    if result.keycount != 4 || result.etterna_version.is_some_and(|v| v != EttVersion::V0723) {
        return Err("unexpected MinaCalc version or keycount".into());
    }
    if result.values.iter().any(|v| !v.is_finite() || *v < 0.0) {
        return Err("invalid skillset output".into());
    }
    Ok(result.values)
}

fn extrapolate(cap: [f64; 8], base: [f64; 8], goal: f64) -> [f64; 8] {
    let exponent = (goal - CAP) / (CAP - BASE);
    std::array::from_fn(|i| {
        if base[i] > 0.0 && cap[i] > base[i] {
            cap[i] * (cap[i] / base[i]).min(MAX_SLOPE).powf(exponent)
        } else { cap[i] }
    })
}

fn round_goal(goal: f64) -> f64 {
    (goal.min(MAX_GOAL) * 10000.0).round() / 10000.0
}

fn calculate(req: Request) -> Result<Value, String> {
    if !req.rate.is_finite() || req.rate <= 0.0 {
        return Err("invalid rate".into());
    }
    let text = osu_text(&req.notes)?;
    let map = parse_mania_beatmap(&text);
    let (vibro, adjusted) = prepare_vibro_chart(&text, req.rate, &map);
    let original = OsuFileParser::parse(&text);
    let rated = adjusted.as_deref().map(OsuFileParser::parse);
    let status = vibro.status.as_str();
    // Cache distinct goals and the extrapolation anchors within each chart/rate.
    let mut cache: HashMap<(bool, u64), Result<[f64; 8], String>> = HashMap::new();
    let mut rows = Vec::with_capacity(req.goals.len());
    for raw in req.goals {
        if !raw.is_finite() || raw <= 0.0 || raw > 1.0 {
            rows.push(json!({"error": "invalid normalized accuracy"}));
            continue;
        }
        let adjusted_goal = rated.as_ref().map(|_| conservative_vibro_accuracy(raw, vibro.judgement_share));
        let use_adjusted = adjusted_goal.is_some_and(|g| g > 0.0);
        let goal = round_goal(if use_adjusted { adjusted_goal.unwrap() } else { raw });
        if goal <= 0.0 {
            rows.push(json!({"error": "goal rounds to zero"}));
            continue;
        }
        let parsed = if use_adjusted { rated.as_ref().unwrap() } else { &original };
        let mut get = |g: f64| cache.entry((use_adjusted, g.to_bits()))
            .or_insert_with(|| at_goal(parsed, req.rate, g)).clone();
        let mut extrapolation_fallback = false;
        let values = match get(goal.min(CAP)) {
            Ok(cap) if goal > CAP => match get(BASE) {
                Ok(base) => Ok(extrapolate(cap, base, goal)),
                Err(_) => { extrapolation_fallback = true; Ok(cap) }
            },
            other => other,
        };
        match values {
            Ok(values) => {
                let named: BTreeMap<&str, f64> = DISPLAY_SKILLSET_ORDER.into_iter().zip(values).collect();
                rows.push(json!({
                    "goal": goal, "values": named, "vibro_status": status,
                    "vibro_adjusted": use_adjusted,
                    "vibro_judgement_share": vibro.judgement_share,
                    "extrapolation_fallback": extrapolation_fallback
                }));
            }
            Err(error) => rows.push(json!({"error": error})),
        }
    }
    Ok(json!({"version": VERSION, "rows": rows, "calc_runs": cache.len()}))
}

fn main() -> io::Result<()> {
    let stdin = io::stdin();
    let mut out = io::BufWriter::new(io::stdout().lock());
    for line in stdin.lock().lines() {
        let line = line?;
        let result = serde_json::from_str::<Request>(&line)
            .map_err(|e| e.to_string()).and_then(calculate);
        let response = result.unwrap_or_else(|e| json!({"error": e}));
        serde_json::to_writer(&mut out, &response)?;
        out.write_all(b"\n")?;
        out.flush()?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn interpolation_anchors() {
        assert_eq!(extrapolate([20.0; 8], [10.0; 8], CAP), [20.0; 8]);
        assert!((extrapolate([20.0; 8], [10.0; 8], 1.0)[0] - 24.0).abs() < 1e-10);
        assert_eq!(extrapolate([10.0; 8], [20.0; 8], 0.99), [10.0; 8]);
    }

    #[test]
    fn actual_wasm_and_goal_cache() {
        let notes = (0..1200).map(|i| ((i % 4) as u8, i * 90, None)).collect();
        let r = calculate(Request { notes, rate: 1.0, goals: vec![0.93, 0.98, 0.99, 0.93] }).unwrap();
        assert_eq!(r["version"], VERSION);
        assert_eq!(r["calc_runs"], 2);
        assert_eq!(r["rows"][0], r["rows"][3]);
        let low = r["rows"][0]["values"]["Overall"].as_f64().unwrap();
        let high = r["rows"][2]["values"]["Overall"].as_f64().unwrap();
        assert!(low > 0.0 && high >= low);
    }

    #[test]
    fn zero_duration_holds_are_taps() {
        let notes = [(0, 19880, Some(19880)), (1, 19987, Some(20095)), (2, 20100, None)];
        let parsed = OsuFileParser::parse(&osu_text(&notes).unwrap());
        assert_eq!(parsed.note_starts, vec![19880.0, 19987.0, 20100.0]);
        assert_eq!(parsed.note_types, vec![1.0, 128.0, 1.0]);
        assert_eq!(parsed.note_ends[1], 20095.0);
        assert!(osu_text(&[(0, 100, Some(99))]).is_err());
        assert!(osu_text(&[(4, 100, Some(100))]).is_err());
    }

    #[test]
    fn collapsed_holds_have_same_ssr_as_taps() {
        let taps: Vec<_> = (0..1200).map(|i| ((i % 4) as u8, i * 90, None)).collect();
        let collapsed = taps.iter().map(|&(c, t, _)| (c, t, Some(t))).collect();
        let a = calculate(Request { notes: taps, rate: 1.0, goals: vec![0.93, 0.98] }).unwrap();
        let b = calculate(Request { notes: collapsed, rate: 1.0, goals: vec![0.93, 0.98] }).unwrap();
        assert_eq!(a, b);
        assert!(a["rows"][0]["values"]["Overall"].as_f64().unwrap() > 0.0);
    }

    #[test]
    fn synthetic_chart_preserves_notes() {
        let text = osu_text(&[(1, -50, Some(500)), (3, 100, None)]).unwrap();
        let parsed = OsuFileParser::parse(&text);
        assert_eq!(parsed.columns, vec![1.0, 3.0]);
        assert_eq!(parsed.note_starts, vec![0.0, 150.0]);
        assert_eq!(parsed.note_ends[0], 550.0);
        assert!(osu_text(&[(4, 0, None)]).is_err());
    }
}
