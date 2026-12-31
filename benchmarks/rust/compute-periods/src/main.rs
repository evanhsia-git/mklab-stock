use std::collections::BTreeMap;
use std::env;
use std::fs;
use std::time::Instant;

#[derive(Clone)]
struct Row {
    date: String,
    close: Option<f64>,
}

fn parse_date(raw: &str) -> Option<String> {
    let digits: String = raw.chars().filter(|c| *c != '-' && *c != '/').collect();
    if digits.len() != 8 || !digits.chars().all(|c| c.is_ascii_digit()) {
        return None;
    }
    let year: i32 = digits[0..4].parse().ok()?;
    let month: u32 = digits[4..6].parse().ok()?;
    let day: u32 = digits[6..8].parse().ok()?;
    if month == 0 || month > 12 || day == 0 {
        return None;
    }
    let leap = year % 4 == 0 && (year % 100 != 0 || year % 400 == 0);
    let max_day = match month {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        2 if leap => 29,
        2 => 28,
        _ => return None,
    };
    if day > max_day { return None; }
    Some(digits)
}

fn valid_closes(rows: &[Row]) -> Vec<(String, f64)> {
    let mut seen: BTreeMap<String, Option<f64>> = BTreeMap::new();
    for row in rows {
        let Some(date) = parse_date(&row.date) else { continue };
        let value = row.close.filter(|v| v.is_finite() && *v > 0.0);
        // Invalid last record still occupies the date, matching Python last-record-wins.
        seen.insert(date, value);
    }
    seen.into_iter().filter_map(|(date, close)| close.map(|v| (date, v))).collect()
}

fn round2(value: f64) -> f64 {
    // Match Python round(value, 2) decimal rounding for the financial output fields.
    format!("{:.2}", value).parse::<f64>().unwrap_or(f64::NAN)
}

fn calculate(rows: &[Row], label: &str) -> Option<f64> {
    let closes = valid_closes(rows);
    if closes.is_empty() { return None; }
    let last = closes.len() - 1;
    let (base_index, base_value) = match label {
        "1D" => {
            if closes.len() < 2 { return None; }
            (last - 1, closes[last - 1].1)
        }
        "YTD" => {
            let year: i32 = closes[last].0[0..4].parse().ok()?;
            let base = (0..last).rev().find(|&i| {
                closes[i].0[0..4].parse::<i32>().map(|y| y < year).unwrap_or(false)
            })?;
            (base, closes[base].1)
        }
        _ => {
            let n = match label {
                "5D" => 5, "20D" => 20, "60D" => 60, "120D" => 120,
                "180D" => 180, "1Y" => 250, "3Y" => 750, "5Y" => 1250,
                "10Y" => 2500, _ => return None,
            };
            if closes.len() < n { return None; }
            (last + 1 - n, closes[last + 1 - n].1)
        }
    };
    let _ = base_index;
    if base_value <= 0.0 { return None; }
    Some(round2((closes[last].1 / base_value - 1.0) * 100.0))
}

fn calculate_all(datasets: &BTreeMap<String, Vec<Row>>, labels: &[&str]) -> BTreeMap<String, BTreeMap<String, Option<f64>>> {
    let mut output = BTreeMap::new();
    for (symbol, rows) in datasets {
        let mut values = BTreeMap::new();
        for label in labels {
            values.insert((*label).to_string(), calculate(rows, label));
        }
        output.insert(symbol.clone(), values);
    }
    output
}

fn json_output(output: &BTreeMap<String, BTreeMap<String, Option<f64>>>) -> String {
    let mut symbols = Vec::new();
    for (symbol, fields) in output {
        let mut values = Vec::new();
        for (label, value) in fields {
            let encoded = value.map(|v| format!("{:?}", v)).unwrap_or_else(|| "null".to_string());
            values.push(format!("{}:{}", json_string(label), encoded));
        }
        symbols.push(format!("{}:{{{}}}", json_string(symbol), values.join(",")));
    }
    format!("{{{}}}", symbols.join(","))
}

fn json_string(value: &str) -> String {
    format!("\"{}\"", value.replace('\\', "\\\\").replace('"', "\\\""))
}

fn peak_rss_bytes() -> Option<u64> {
    let status = fs::read_to_string("/proc/self/status").ok()?;
    for line in status.lines() {
        if let Some(rest) = line.strip_prefix("VmHWM:") {
            let kb = rest.split_whitespace().next()?.parse::<u64>().ok()?;
            return Some(kb * 1024);
        }
    }
    None
}

fn parse_arg(args: &[String], key: &str, default: usize) -> usize {
    args.windows(2).find(|pair| pair[0] == key)
        .and_then(|pair| pair[1].parse().ok()).unwrap_or(default)
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<String> = env::args().collect();
    let input = args.windows(2).find(|pair| pair[0] == "--input")
        .map(|pair| pair[1].clone()).ok_or("missing --input")?;
    let iterations = parse_arg(&args, "--iterations", 2);
    let warmups = parse_arg(&args, "--warmups", 2);
    let rounds = parse_arg(&args, "--rounds", 7);
    let labels = ["1D", "5D", "20D", "60D", "120D", "180D", "YTD", "1Y", "3Y", "5Y", "10Y"];

    let raw = fs::read_to_string(input)?;
    let mut datasets: BTreeMap<String, Vec<Row>> = BTreeMap::new();
    for line in raw.lines() {
        let fields: Vec<&str> = line.split('\t').collect();
        if fields.len() != 3 { return Err("invalid TSV row".into()); }
        let close = if fields[2].is_empty() { None } else { fields[2].parse::<f64>().ok() };
        datasets.entry(fields[0].to_string()).or_default().push(Row {
            date: fields[1].to_string(), close
        });
    }
    if datasets.is_empty() { return Err("empty input".into()); }

    for _ in 0..warmups {
        for _ in 0..iterations { let _ = calculate_all(&datasets, &labels); }
    }
    let mut wall = Vec::new();
    let mut final_output = BTreeMap::new();
    for _ in 0..rounds {
        let start = Instant::now();
        for _ in 0..iterations { final_output = calculate_all(&datasets, &labels); }
        wall.push(start.elapsed().as_secs_f64());
    }
    let mut sorted = wall.clone();
    sorted.sort_by(|a, b| a.partial_cmp(b).unwrap());
    let median = if sorted.len() % 2 == 1 { sorted[sorted.len()/2] }
        else { (sorted[sorted.len()/2 - 1] + sorted[sorted.len()/2]) / 2.0 };
    let count = iterations * datasets.len() * labels.len();
    let rss = peak_rss_bytes().map(|v| v.to_string()).unwrap_or_else(|| "null".to_string());
    let wall_json = wall.iter().map(|v| format!("{:.9}", v)).collect::<Vec<_>>().join(",");
    let output_json = json_output(&final_output);
    println!("{{\"measurement\":{{\"iterations_per_round\":{},\"warmup_rounds\":{},\"measured_rounds\":{},\"calculations_per_round\":{},\"wall_seconds\":[{}],\"wall_median_seconds\":{:.9},\"wall_min_seconds\":{:.9},\"wall_max_seconds\":{:.9},\"calculations_per_second\":{:.6},\"peak_rss_bytes\":{}}},\"output\":{}}}",
        iterations, warmups, rounds, count, wall_json, median, sorted[0], sorted[sorted.len()-1],
        count as f64 / median, rss, output_json);
    Ok(())
}


#[cfg(test)]
mod tests {
    use super::*;

    fn row(date: &str, close: Option<f64>) -> Row {
        Row { date: date.to_string(), close }
    }

    #[test]
    fn validates_calendar_dates() {
        assert!(parse_date("2024-02-29").is_some());
        assert!(parse_date("2026-02-29").is_none());
        assert!(parse_date("2026-02-30").is_none());
        assert!(parse_date("20261224").is_some());
    }

    #[test]
    fn last_duplicate_record_wins_even_when_invalid() {
        let rows = vec![
            row("2026-01-01", Some(100.0)),
            row("2026-01-02", Some(110.0)),
            row("2026-01-02", None),
            row("2026-01-03", Some(120.0)),
        ];
        let valid = valid_closes(&rows);
        assert_eq!(valid.len(), 2);
        assert_eq!(valid[1].0, "20260103");
        assert_eq!(calculate(&rows, "20D"), None);
    }

    #[test]
    fn computes_trading_day_and_daily_periods() {
        let rows = vec![
            row("2026-01-01", Some(100.0)),
            row("2026-01-02", Some(101.0)),
            row("2026-01-05", Some(102.0)),
            row("2026-01-06", Some(103.0)),
            row("2026-01-07", Some(104.0)),
        ];
        assert_eq!(calculate(&rows, "5D"), Some(4.0));
        assert_eq!(calculate(&rows, "1D"), Some(0.97));
        assert_eq!(calculate(&rows, "20D"), None);
    }

    #[test]
    fn ytd_uses_previous_calendar_year_last_close() {
        let rows = vec![
            row("2025-12-30", Some(98.0)),
            row("2025-12-31", Some(100.0)),
            row("2026-01-02", Some(110.0)),
            row("2026-12-24", Some(120.0)),
        ];
        assert_eq!(calculate(&rows, "YTD"), Some(20.0));
    }
}
