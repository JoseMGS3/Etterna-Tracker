//! MIT upstream Mania Tracker algorithms, pinned in Cargo.toml.
//! Separate from the validated phase 2 worker; no score credit is calculated here.
use std::io::{self, BufRead, Write};
use std::panic::{catch_unwind, AssertUnwindSafe};

use chart_pipeline::{
    classifier::{ChartContext, ClassifyInput, DanVerdictHalf},
    companella::classify_chart_with_companella,
    lean::{is_hybrid_chart, lean_classification, chord_jack_rows, hybrid_ln_sections_for},
    msd::{compute_msd, MsdOptions},
    json::stringify,
};
use dan_core::{parse_mania_beatmap, star_rating::calculate_mania_star_rating,
    motion_features::motion_features, rice_shape::rice_shape, note_bpm::compute_note_bpm};
use leoblack_ett::OsuFileParser;
use serde::Deserialize;
use serde_json::{json, Value};

const REV: &str = "ed96e5341fa5d73d13dbccbb2556c1aedee14a68";
const VERSION: &str = "dan-chart-v1";

#[derive(Deserialize)]
struct Request {
    osu_text: String,
    expected_notes: Vec<(i32, i64, Option<i64>)>,
    od: f64,
    rate: f64,
    #[serde(default)]
    adjust_vibro: bool,
    #[serde(default)]
    theoretical_rate: bool,
}

fn half(h: &DanVerdictHalf) -> Value {
    json!({"family": if h.kind == "ln" {"ln"} else {"rice"},
           "label": h.label, "variant": h.variant, "display_name": h.display_name,
           "raw_dan": h.raw_dan, "source": h.source, "confidence": h.confidence,
           "boundary": h.boundary, "raw": h.raw})
}

// Match upstream dan_core::labels::rate_or_one's accepted interval.
// Reject invalid rates rather than silently rating them at 1.0x.
fn supported_rate(rate: f64) -> bool {
    rate.is_finite() && rate > 0.4 && rate < 2.5
}

fn calculate(req: Request) -> Result<Value, String> {
    if req.theoretical_rate {
        // The ordinary pinned engine must fail closed: its dependency
        // silently normalizes out-of-range rates to 1x. An isolated patched
        // theoretical engine must prove it accepts the exact played rate.
        if supported_rate(req.rate) || !req.rate.is_finite() || req.rate <= 0.0
            || dan_core::labels::rate_or_one(Some(req.rate)) != req.rate {
            return Err("exact theoretical rate unavailable".into());
        }
    } else if !supported_rate(req.rate) {
        return Err("rate outside supported interval: 0.4 < rate < 2.5".into());
    }
    if !req.od.is_finite() || !(0.0..=10.0).contains(&req.od) {
        return Err("invalid OD".into());
    }
    let map = parse_mania_beatmap(&req.osu_text);
    if map.key_count != 4 || map.notes.is_empty() || (map.od - req.od).abs() > 1e-9 {
        return Err("expected nonempty 4K chart with the requested OD".into());
    }
    let mut parsed_notes = Vec::with_capacity(map.notes.len());
    for n in &map.notes {
        if !(0..4).contains(&n.column) || !n.time.is_finite() || n.time.fract() != 0.0
            || !n.end_time.is_finite() || n.end_time.fract() != 0.0
            || (n.is_hold && n.end_time < n.time) {
            return Err("invalid parsed note geometry".into());
        }
        parsed_notes.push((n.column, n.time as i64,
            (n.is_hold && n.end_time > n.time).then_some(n.end_time as i64)));
    }
    parsed_notes.sort_unstable();
    let mut expected = req.expected_notes;
    expected.sort_unstable();
    if parsed_notes != expected {
        return Err("upstream parser geometry differs from imported notes".into());
    }
    let parsed = OsuFileParser::parse(&req.osu_text);
    // Mirrors the pinned dan-calc::estimate entry point, retaining full
    // classifier evidence (including boundaries and dan eligibility).
    let msd = compute_msd(&req.osu_text, &MsdOptions {
        key_count: Some(4), rate: Some(req.rate), adjust_vibro: req.adjust_vibro,
        include_ln_skill: true, ..Default::default()
    }, &map, Some(&parsed)).ok_or("MSD computation failed")?;
    if msd.etterna_version != "0.72.3" {
        return Err(format!("unexpected MinaCalc version: {}", msd.etterna_version));
    }
    let star = calculate_mania_star_rating(&map.notes, map.key_count, 1.0);
    let input = ClassifyInput {
        rate: (req.rate != 1.0).then_some(req.rate),
        star_rating: (star.is_finite() && star > 0.0).then_some(star),
        total_length: (map.total_length > 0.0).then_some(map.total_length / 1000.0),
        version: map.version.clone(),
        adjust_vibro: req.adjust_vibro,
        file_speed: Some(1.0),
        ..Default::default()
    };
    let ctx = ChartContext::new(&req.osu_text, &map, &parsed);
    let c = classify_chart_with_companella(&ctx, &input, Some(msd.msd_values()))
        .map_err(|e| format!("upstream classifier: {:?}", e))?;
    let hybrid = is_hybrid_chart(c.key_count, Some(c.ln_ratio), c.ln_rice_share, c.ln_work_share);
    let msd_json: Value = serde_json::from_str(&stringify(&msd.to_js()).ok_or("MSD serialization failed")?)
        .map_err(|e| e.to_string())?;
    let mut output = json!({
        "version": VERSION, "upstream_revision": REV,
        "rate": req.rate, "od": map.od, "supported": c.supported,
        "category": if hybrid {"hybrid"} else {match c.primary.as_ref() {
            Some(p) if p.kind == "ln" => "ln", Some(_) => "rice", None => "unrated"
        }},
        "hybrid": hybrid, "ln_ratio": c.ln_ratio,
        "ln_effective_ratio": c.ln_effective_ratio, "ln_work_share": c.ln_work_share,
        "ln_rice_share": c.ln_rice_share, "ln_rating_identity": c.ln_rating_identity,
        "primary": c.primary.as_ref().map(half), "rice": c.rc.as_ref().map(half), "ln": c.ln.as_ref().map(half),
        "sunny_sr": c.sunny_sr, "verdict_text": c.verdict_text,
        "vibro": c.analysis.vibro, "ln_vibro": c.analysis.ln_vibro,
        "vibro_status": c.analysis.vibro_analysis.as_ref().map(|v| v.status.as_str()),
        "structurally_eligible": c.analysis.dan_eligibility.eligible,
        "eligibility_reason": c.analysis.dan_eligibility.reason,
        "companella_pending": c.companella_pending,
        "warnings": c.warnings, "msd": msd_json
    });
    // Upstream stores structural classification at base rate; played-rate
    // MinaCalc values are combined with that evidence by the tile classifier.
    if req.rate == 1.0 {
        let kc = map.key_count as f64;
        let mut lean = lean_classification(c, compute_note_bpm(&req.osu_text),
            motion_features(&map.notes, kc),
            rice_shape(&map.notes, kc, map.timing_points.as_deref(), map.bpm),
            chord_jack_rows(&map.notes));
        // Secondary LN evidence is optional: an unsupported section
        // calculation must not erase a valid primary chart verdict.
        let section_error = match hybrid_ln_sections_for(&lean, &req.osu_text) {
            Ok(sections) => { lean.ln_sections = sections; None },
            Err(err) => Some(format!("{:?}", err))
        };
        let classification: Value = serde_json::from_str(
            &stringify(&lean.to_js()).ok_or("structural classification serialization failed")?)
            .map_err(|e| e.to_string())?;
        output["tile_base"] = json!({
            "policy": "upstream_lean_base_v1",
            "classification": classification,
            "length_seconds": map.total_length / 1000.0,
            "ln_sections_error": section_error
        });
    }
    if req.theoretical_rate {
        output["theoretical_rate"] = json!(true);
        output["classifier_rate"] = json!(dan_core::labels::rate_or_one(Some(req.rate)));
    }
    Ok(output)
}

fn main() -> io::Result<()> {
    let stdin = io::stdin();
    let mut out = io::BufWriter::new(io::stdout().lock());
    for line in stdin.lock().lines() {
        let line = line?;
        let result = catch_unwind(AssertUnwindSafe(|| serde_json::from_str::<Request>(&line)
            .map_err(|e| e.to_string()).and_then(calculate)));
        let value = match result {
            Ok(Ok(value)) => value,
            Ok(Err(error)) => json!({"error": error}),
            Err(_) => json!({"error": "upstream native panic"}),
        };
        serde_json::to_writer(&mut out, &value)?;
        out.write_all(b"\n")?;
        out.flush()?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fixture(holds: bool) -> Request {
        let mut text = String::from("osu file format v14\n[General]\nMode:3\n[Metadata]\nTitle:Fixture\nVersion:4K\n[Difficulty]\nCircleSize:4\nOverallDifficulty:8\n[TimingPoints]\n0,480,4,2,0,100,1,0\n[HitObjects]\n");
        let mut notes = vec![];
        for i in 0..800_i64 {
            let col = (i % 4) as i32;
            let head = i * 120;
            let x = 64 + 128 * col;
            let tail = holds.then_some(head + 350);
            if let Some(end) = tail {
                text.push_str(&format!("{x},192,{head},128,0,{end}:0:0:0:0:\n"));
            } else {
                text.push_str(&format!("{x},192,{head},1,0,0:0:0:0:\n"));
            }
            notes.push((col,head,tail));
        }
        Request { osu_text: text, expected_notes: notes, od: 8.0, rate: 1.0, adjust_vibro: false, theoretical_rate: false }
    }

    #[test]
    fn tile_evidence_is_base_rate_only() {
        let base = calculate(fixture(false)).unwrap();
        let evidence = &base["tile_base"];
        assert_eq!(evidence["policy"], "upstream_lean_base_v1");
        assert_eq!(evidence["classification"]["keyCount"], 4);
        assert!(evidence["classification"]["patterns"].is_array());
        assert!(evidence["classification"]["clusters"].is_array());
        assert!(evidence["classification"]["jackDemand"]["detected"].is_boolean());
        assert!(evidence["length_seconds"].as_f64().unwrap() > 0.0);
        let mut faster = fixture(false);
        faster.rate = 1.5;
        assert!(calculate(faster).unwrap().get("tile_base").is_none());
    }

    #[test]
    fn geometry_mismatch_fails_closed() {
        let mut req = fixture(false);
        req.expected_notes[0].1 += 1;
        assert!(calculate(req).unwrap_err().contains("geometry differs"));
    }

    #[test]
    fn rate_bounds_match_upstream() {
        use dan_core::labels::rate_or_one;
        for rate in [0.0, 0.39, 0.4, 2.5, 2.51, 3.0, f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
            assert!(!supported_rate(rate));
            let mut req = fixture(false);
            req.rate = rate;
            assert!(calculate(req).unwrap_err().contains("rate outside"));
        }
        for rate in [0.400001, 0.41, 0.45, 0.5, 1.0, 2.0, 2.2, 2.49, 2.499999] {
            assert!(supported_rate(rate));
            assert_eq!(rate_or_one(Some(rate)), rate);
        }
    }

    #[test]
    fn theoretical_rate_is_explicit_and_never_silently_normalized() {
        for rate in [0.39, 0.4, 2.5, 3.0] {
            let mut req = fixture(false);
            req.rate = rate;
            req.theoretical_rate = true;
            if dan_core::labels::rate_or_one(Some(rate)) != rate {
                assert!(calculate(req).unwrap_err().contains("exact theoretical rate unavailable"));
            } else {
                let output=calculate(req).unwrap();
                assert_eq!(output["rate"], rate);
                assert_eq!(output["classifier_rate"], rate);
                assert_eq!(output["theoretical_rate"], true);
                assert_eq!(output["msd"]["etternaVersion"], "0.72.3");
            }
        }
    }

    #[test]
    fn matches_public_dan_calc_entrypoint() {
        for holds in [false, true] {
            let mut rates=vec![0.41, 0.45, 0.75, 1.0, 1.25, 1.5, 2.0, 2.2, 2.49];
            if dan_core::labels::rate_or_one(Some(3.0))==3.0 {
                rates.extend([0.39,0.4,2.5,3.0]);
            }
            for rate in rates {
                let mut req = fixture(holds);
                req.rate = rate;
                req.theoretical_rate = !supported_rate(rate);
                let reference = dan_calc::estimate(&req.osu_text, &dan_calc::Options {
                    rate, ..Default::default()
                }).unwrap();
                let ours = calculate(req).unwrap();
                assert_eq!(ours["supported"], reference.supported);
                assert_eq!(ours["hybrid"], reference.hybrid);
                assert!((ours["ln_ratio"].as_f64().unwrap() - reference.ln_ratio).abs() < 1e-10);
                for (key, half) in [("primary", reference.primary), ("rice", reference.rice), ("ln", reference.ln)] {
                    if let Some(h) = half {
                        assert_eq!(ours[key]["label"], h.label);
                        assert_eq!(ours[key]["source"], h.source);
                        assert!((ours[key]["raw_dan"].as_f64().unwrap() - h.raw_dan).abs() < 1e-10);
                    } else {
                        assert!(ours[key].is_null());
                    }
                }
                for (key, value) in reference.msd.unwrap() {
                    assert!((ours["msd"]["values"][key.as_str()].as_f64().unwrap() - value).abs() < 1e-8);
                }
            }
        }
    }

    #[test]
    fn native_rice_and_ln() {
        let rice = calculate(fixture(false)).unwrap();
        assert_eq!(rice["version"], VERSION);
        assert_eq!(rice["category"], "rice");
        assert!(rice["rice"]["raw_dan"].is_number());
        let ln = calculate(fixture(true)).unwrap();
        assert_eq!(ln["ln_ratio"], 1.0);
        assert!(ln["msd"]["lnSkill"]["rating"].is_number());
        assert!(ln["msd"]["values"]["LN"].is_number());
    }
}
