// Local adapter only; upstream analyzer files are unchanged.
// Input: count, followed by mask and played-time milliseconds per row.
use leoblack_patterns::{Chart, NoteType, TimeItem, PatternReport, FoundPattern, analyze_pattern_from_chart, find};
use std::io::{self, Read};

fn chart_from_rows(rows: &[(u8, f64)]) -> Result<Chart, String> {
    if rows.len() < 2 || rows.len() > 500_000 { return Err("Invalid row count".into()); }
    let first=rows[0].1;
    let mut prev=f64::NEG_INFINITY;
    let mut notes=Vec::with_capacity(rows.len());
    for &(mask,t) in rows {
        if mask==0 || mask>15 || !t.is_finite() || t<0.0 || t<=prev || t>6_000_000.0 {
            return Err("Invalid 4K temporal row".into());
        }
        prev=t;
        let data=(0..4).map(|lane| if mask & (1<<lane)!=0 {NoteType::Normal} else {NoteType::Nothing}).collect();
        notes.push(TimeItem {time:t-first,data});
    }
    // Rice/head projection only. No invented hold tails or scroll events.
    Ok(Chart{keys:4.0,notes,bpm:vec![],sv:vec![]})
}
fn analyze(rows:&[(u8,f64)]) -> Result<(PatternReport,Vec<FoundPattern>),String> {
    let chart=chart_from_rows(rows)?;
    let report=analyze_pattern_from_chart(&chart)?;
    let mut patterns=find(&chart)?;
    patterns.retain(|p| matches!(p.pattern,leoblack_patterns::CorePattern::Stream|leoblack_patterns::CorePattern::Chordstream|leoblack_patterns::CorePattern::Jacks));
    Ok((report,patterns))
}
fn run() -> Result<(),String> {
    let mut input=String::new();
    io::stdin().read_to_string(&mut input).map_err(|e|e.to_string())?;
    let mut tokens=input.split_whitespace();
    let n=tokens.next().ok_or("Missing row count")?.parse::<usize>().map_err(|e|e.to_string())?;
    if !(2..=500_000).contains(&n){return Err("Invalid row count".into());}
    let mut rows=Vec::with_capacity(n);
    for _ in 0..n {
        let m=tokens.next().ok_or("Missing mask")?.parse::<u8>().map_err(|e|e.to_string())?;
        let t=tokens.next().ok_or("Missing time")?.parse::<f64>().map_err(|e|e.to_string())?;
        rows.push((m,t));
    }
    if tokens.next().is_some(){return Err("Unexpected tokens".into());}
    let (r,found)=analyze(&rows)?;
    println!("REPORT\t{}\t{}\t{}\t{}",r.category,r.mode_tag.as_str(),r.duration,r.ln_percent);
    for c in &r.clusters {
        let types=c.specific_types.iter().map(|(s,w)|format!("{}={}",s.as_str(),w)).collect::<Vec<_>>().join("|");
        println!("CLUSTER\t{}\t{}\t{}\t{}\t{}\t{}\t{}",c.pattern.as_str(),c.name(),c.bpm,c.amount,c.importance(),c.mixed,types);
    }
    for p in found {
        println!("FOUND\t{}\t{}\t{}\t{}\t{}\t{}",p.pattern.as_str(),p.specific_type.map(|s|s.as_str()).unwrap_or(""),p.start,p.end,p.ms_per_beat,p.mixed);
    }
    println!("END");
    Ok(())
}
fn main(){if let Err(e)=run(){eprintln!("{e}");std::process::exit(1);}}

#[cfg(test)]
mod tests {
    use super::*;

    // core_stream requires first and fifth primitive to differ. A cyclic
    // four-column roll fails this predicate in every five-row window.
    // This five-row cycle has no repeated adjacent lanes, including wrap.
    const LANES: [usize; 5] = [0, 1, 2, 3, 1];

    fn stream_rows(n: usize, interval: f64) -> Vec<(u8, f64)> {
        (0..n).map(|i| (1u8 << LANES[i % LANES.len()], i as f64 * interval)).collect()
    }

    #[test]
    fn direct_matches_osu_parser_for_integer_rice() {
        let rows = stream_rows(128, 75.0);
        let chart = chart_from_rows(&rows).unwrap();
        let mut osu = "osu file format v14\n\n[General]\nMode:3\n\n[Difficulty]\nCircleSize:4\n\n[TimingPoints]\n0,300,4,2,0,100,1,0\n\n[HitObjects]\n".to_string();
        for i in 0..128 {
            osu += &format!("{},192,{},1,0,0:0:0:0:\n", 64 + 128 * LANES[i % LANES.len()], 75 * i);
        }
        let from_text = leoblack_patterns::analyze_pattern_from_text(&osu).unwrap();
        let from_chart = analyze_pattern_from_chart(&chart).unwrap();
        assert_eq!(from_text, from_chart);
        assert!(!from_chart.clusters.is_empty());
        assert!(from_chart.clusters.iter().any(|c| c.pattern == leoblack_patterns::CorePattern::Stream && c.bpm == 200.0));
    }

    #[test]
    fn rate_is_recomputed_and_invalid_rows_rejected() {
        let rows = stream_rows(64, 75.0);
        let fast: Vec<_> = rows.iter().map(|&(m,t)| (m,t/1.5)).collect();
        let (base, base_found) = analyze(&rows).unwrap();
        let (faster, fast_found) = analyze(&fast).unwrap();
        assert!(!base_found.is_empty());
        assert_eq!(base_found.len(), fast_found.len());
        assert!(base.clusters.iter().any(|c| c.pattern == leoblack_patterns::CorePattern::Stream && c.bpm == 200.0));
        assert!(faster.clusters.iter().any(|c| c.pattern == leoblack_patterns::CorePattern::Stream && c.bpm == 300.0));
        assert!((faster.duration - base.duration / 1.5).abs() < 1e-9);
        assert!(chart_from_rows(&[(1,0.0),(2,0.0)]).is_err());
    }

    #[test]
    fn four_lane_cycle_preserves_upstream_empty_detection() {
        let rows: Vec<_> = (0..128).map(|i| (1u8 << (i % 4), i as f64 * 75.0)).collect();
        let (report, found) = analyze(&rows).unwrap();
        assert!(found.is_empty());
        assert!(report.clusters.is_empty());
    }

    #[test]
    fn chordstream_at_constant_bpm() {
        let rows: Vec<_> = (0..64).map(|i| (if i % 2 == 0 { 3 } else { 12 }, i as f64 * 75.0)).collect();
        let (report, found) = analyze(&rows).unwrap();
        assert!(found.iter().any(|p| p.pattern == leoblack_patterns::CorePattern::Chordstream));
        assert!(report.clusters.iter().any(|c| c.pattern == leoblack_patterns::CorePattern::Chordstream && c.bpm == 200.0));
    }
}
