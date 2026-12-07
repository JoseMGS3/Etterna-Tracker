//! Experimental native-only MinaCalc v527 worker. No Dan dependencies.
use minacalc_rs::{Calc, CalcConfig, CalcMode, Note, SkillsetScores};
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::BTreeMap;
use std::io::{self, BufRead, Write};

const VERSION: i32 = 527;
const REV: &str = "99a9d6a2995e57f9e134b2175aecc337fbb80efd";
const POLICY: &str = "native-minacalc-527-row-v1";
const GOAL_CAP: f32 = 0.965;
const MAX_ROWS: usize = 250_000;
const MAX_SECONDS: f64 = 3600.0;
const MAX_REQUEST_BYTES: usize = 16 * 1024 * 1024;
const SKILLS: [&str; 8] = ["Overall","Stream","Jumpstream","Handstream","Stamina","JackSpeed","Chordjack","Technical"];

#[derive(Deserialize)]
#[serde(tag = "command", rename_all = "snake_case", deny_unknown_fields)]
enum Request {
    Info {},
    // Already serialized native note rows at 1x: [column mask, time in seconds].
    Ssr { rows: Vec<(u32, f64)>, rate: f32, goals: Vec<f32> },
    Msd { rows: Vec<(u32, f64)>, rates: Vec<f32> },
}

fn calculator() -> Result<Calc, String> {
    if Calc::version() != VERSION { return Err("unexpected CalcVersion".into()); }
    Calc::with_config(CalcConfig {
        ssr_goal_cap: GOAL_CAP, low_acc_cutoff: 0.9, ssr_rating_cap: Some(40.0),
        default_score_goal: 0.93, grind_scaling: true, ..CalcConfig::default()
    }).map_err(|e| e.to_string())
}
fn validate_rows(rows: Vec<(u32, f64)>) -> Result<Vec<Note>, String> {
    if rows.is_empty() || rows.len() > MAX_ROWS { return Err("row count out of bounds".into()); }
    let mut previous = None;
    let mut out = Vec::with_capacity(rows.len());
    for (mask, time) in rows {
        if mask == 0 || mask > 15 || !time.is_finite() || !(0.0..=MAX_SECONDS).contains(&time) {
            return Err("invalid 4K note mask or row time".into());
        }
        if previous.is_some_and(|p| time < p) { return Err("rows must be ordered by time".into()); }
        previous = Some(time);
        // Distinct native rows may have equal elapsed times. Retain them.
        out.push(Note { notes: mask, row_time: time as f32 });
    }
    Ok(out)
}
fn valid_rate(rate: f32) -> bool { rate.is_finite() && (0.7..=2.0).contains(&rate) }
fn values(s: SkillsetScores) -> Result<BTreeMap<&'static str, f32>, String> {
    let v = [s.overall,s.stream,s.jumpstream,s.handstream,s.stamina,s.jackspeed,s.chordjack,s.technical];
    if v.iter().any(|x| !x.is_finite() || *x < 0.0) { return Err("invalid calculator output".into()); }
    Ok(SKILLS.into_iter().zip(v).collect())
}
fn info() -> Value {
    json!({"schema":POLICY,"calc_version":Calc::version(),"reference_etterna":"0.75.1",
           "binding_revision":REV,"binding_version":"527.1.0","experimental":true,
           "ssr_goal_cap":GOAL_CAP,"low_acc_cutoff":0.9,"ssr_rating_cap":40,
           "msd_goal":0.93,"grind_scaling":true,"keycount":4,"max_rows":MAX_ROWS,
           "max_seconds":MAX_SECONDS})
}
fn calculate(req: Request) -> Result<Value, String> {
    match req {
        Request::Info {} => {
            if Calc::version() != VERSION { return Err("unexpected CalcVersion".into()); }
            Ok(info())
        }
        Request::Ssr { rows, rate, goals } => {
            if !valid_rate(rate) || goals.is_empty() || goals.len()>64 ||
                goals.iter().any(|g| !g.is_finite() || *g<=0.0 || *g>1.0) {
                return Err("invalid rate or goals".into());
            }
            let notes=validate_rows(rows)?;
            let calc=calculator()?;
            let mut result=Vec::new();
            for goal in goals {
                let effective_goal=goal.min(GOAL_CAP);
                let r=calc.calc_at_rate_detailed(&notes,rate,goal,4,CalcMode::Ssr)
                    .map_err(|e| e.to_string())?;
                if !r.grind_scaler.is_finite() || r.grind_scaler < 0.0 {
                    return Err("invalid grind scaler".into());
                }
                result.push(json!({"goal":goal,"effective_goal":effective_goal,
                    "values":values(r.scores)?,"grind_scaler":r.grind_scaler}));
            }
            Ok(json!({"schema":POLICY,"calc_version":VERSION,"mode":"ssr","rate":rate,"rows":result}))
        }
        Request::Msd { rows, rates } => {
            if rates.is_empty() || rates.len()>64 || rates.iter().any(|r| !valid_rate(*r)) {
                return Err("invalid rates".into());
            }
            let notes=validate_rows(rows)?;
            let calc=calculator()?;
            let mut result=Vec::new();
            for rate in rates {
                let scores=calc.calc_at_rate(&notes,rate,0.93,4,CalcMode::Msd)
                    .map_err(|e| e.to_string())?;
                result.push(json!({"rate":rate,"values":values(scores)?}));
            }
            Ok(json!({"schema":POLICY,"calc_version":VERSION,"mode":"msd","rows":result}))
        }
    }
}

fn main() -> io::Result<()> {
    let stdin=io::stdin();
    let mut input=stdin.lock();
    let mut output=io::BufWriter::new(io::stdout().lock());
    // Limit retained bytes even for malformed oversized JSON lines.
    let mut line=Vec::new();
    loop {
        line.clear();
        let mut over=false;
        let mut received=false;
        loop {
            let buf=input.fill_buf()?;
            if buf.is_empty() { break; }
            received=true;
            let end=buf.iter().position(|b| *b==b'\n');
            let take=end.map_or(buf.len(),|i| i+1);
            if !over && line.len()+take<=MAX_REQUEST_BYTES { line.extend_from_slice(&buf[..take]); }
            else { over=true; }
            input.consume(take);
            if end.is_some() { break; }
        }
        if !received { break; }
        let response=if over { json!({"error":"request too large"}) }
        else { serde_json::from_slice::<Request>(&line).map_err(|e| e.to_string())
            .and_then(calculate).unwrap_or_else(|e| json!({"error":e})) };
        serde_json::to_writer(&mut output,&response)?;
        output.write_all(b"\n")?;
        output.flush()?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    fn stream() -> Vec<(u32,f64)> {
        (0..1200).map(|i| (1 << (i%4), i as f64 * 0.09)).collect()
    }
    #[test]
    fn version_and_native_cap() {
        assert_eq!(Calc::version(),527);
        let out=calculate(Request::Ssr{rows:stream(),rate:1.0,goals:vec![0.93,0.965,0.98,1.0]}).unwrap();
        assert!(out["rows"][0]["values"]["Overall"].as_f64().unwrap()>0.0);
        assert_eq!(out["rows"][1]["values"],out["rows"][2]["values"]);
        assert_eq!(out["rows"][1]["values"],out["rows"][3]["values"]);
        assert_eq!(out["rows"][1]["effective_goal"],out["rows"][3]["effective_goal"]);
    }
    #[test]
    fn msd_rates_and_repeated_requests() {
        let a=calculate(Request::Msd{rows:stream(),rates:vec![0.7,1.,1.05,2.,1.]}).unwrap();
        assert_eq!(a["rows"][1],a["rows"][4]);
        assert!(a["rows"][3]["values"]["Overall"].as_f64().unwrap()>a["rows"][0]["values"]["Overall"].as_f64().unwrap());
        assert_eq!(a,calculate(Request::Msd{rows:stream(),rates:vec![0.7,1.,1.05,2.,1.]}).unwrap());
    }
    #[test]
    fn malformed_rows_and_goals_are_rejected() {
        for r in [vec![],vec![(16,0.)],vec![(0,0.)],vec![(1,-1.)],vec![(1,2.),(2,1.)],vec![(1,3601.)]] {
            assert!(calculate(Request::Msd{rows:r,rates:vec![1.]}).is_err());
        }
        assert!(calculate(Request::Ssr{rows:stream(),rate:2.1,goals:vec![0.97]}).is_err());
        assert!(calculate(Request::Ssr{rows:stream(),rate:1.,goals:vec![1.1]}).is_err());
        assert!(serde_json::from_str::<Request>(r#"{"command":"info","custom_cap":1.0}"#).is_err());
        assert!(serde_json::from_str::<Request>(r#"{"command":"info"}"#).is_ok());
        assert!(serde_json::from_str::<Request>(r#"{"command":"msd","rows":[[1,0]],"rates":[1.0],"custom_cap":1.0}"#).is_err());
        assert!(serde_json::from_str::<Request>(r#"{"command":"ssr","rows":[[1,0]],"rate":1.0,"goals":[0.98],"custom_cap":1.0}"#).is_err());
    }
    #[test]
    fn native_row_identity_is_not_inferred_from_equal_time() {
        let notes=validate_rows(vec![(3,0.),(4,0.),(8,0.125)]).unwrap();
        assert_eq!(notes.len(),3);
        assert_eq!(notes[0].notes,3);
        assert_eq!(notes[1].notes,4);
    }
}
