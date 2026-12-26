//! Optional in-process numeric core used only by the R4-A integration prototype.
//! The production Python module and all production workflows remain unchanged.

use std::slice;

fn rounded(value: f64, digits: usize) -> f64 {
    format!("{:.*}", digits, value).parse().unwrap_or(f64::NAN)
}
fn sma(values: &[f64], n: usize) -> Option<f64> {
    if values.len() < n { None } else {
        Some(rounded(values[values.len()-n..].iter().sum::<f64>() / n as f64, 2))
    }
}
fn ema(values: &[f64], n: usize) -> Vec<f64> {
    if values.is_empty() { return vec![]; }
    let k = 2.0 / (n as f64 + 1.0);
    let mut out = vec![values[0]];
    for value in values.iter().skip(1) {
        let previous = *out.last().unwrap_or(&values[0]);
        out.push(value * k + previous * (1.0-k));
    }
    out
}
fn rsi(closes: &[f64], n: usize) -> Option<f64> {
    if closes.len() < n+1 { return None; }
    let mut gains=Vec::new(); let mut losses=Vec::new();
    for pair in closes.windows(2) {
        let diff=pair[1]-pair[0];
        gains.push(diff.max(0.0)); losses.push((-diff).max(0.0));
    }
    let avg_gain=gains[gains.len()-n..].iter().sum::<f64>()/n as f64;
    let avg_loss=losses[losses.len()-n..].iter().sum::<f64>()/n as f64;
    if avg_loss==0.0 { return Some(100.0); }
    let rs=avg_gain/avg_loss;
    Some(rounded(100.0-100.0/(1.0+rs),1))
}
fn macd(closes: &[f64]) -> (Option<f64>,Option<f64>,Option<f64>) {
    if closes.len()<35 { return (None,None,None); }
    let fast=ema(closes,12); let slow=ema(closes,26);
    let n=fast.len().min(slow.len());
    let dif:Vec<f64>=(0..n).map(|i| fast[fast.len()-n+i]-slow[slow.len()-n+i]).collect();
    let signal=ema(&dif,9);
    let d=*dif.last().unwrap_or(&f64::NAN);
    let e=*signal.last().unwrap_or(&f64::NAN);
    (Some(rounded(d,2)),Some(rounded(e,2)),Some(rounded(d-e,2)))
}
fn kd(highs: &[f64], lows: &[f64], closes: &[f64], n: usize) -> (Option<f64>,Option<f64>) {
    if closes.len()<n || highs.len()!=closes.len() || lows.len()!=closes.len() { return (None,None); }
    let (mut k,mut d)=(50.0,50.0);
    for i in n-1..closes.len() {
        let hi=highs[i+1-n..=i].iter().copied().fold(f64::NEG_INFINITY,f64::max);
        let lo=lows[i+1-n..=i].iter().copied().fold(f64::INFINITY,f64::min);
        let rsv=if hi==lo {50.0} else {(closes[i]-lo)/(hi-lo)*100.0};
        k=k*2.0/3.0+rsv/3.0; d=d*2.0/3.0+k/3.0;
    }
    (Some(rounded(k,1)),Some(rounded(d,1)))
}
fn calculate(closes:&[f64],highs:&[f64],lows:&[f64])->[f64;10] {
    let (dif,dea,hist)=macd(closes); let (kk,kd)=kd(highs,lows,closes,9);
    [
        sma(closes,5).unwrap_or(f64::NAN),
        sma(closes,10).unwrap_or(f64::NAN),
        sma(closes,20).unwrap_or(f64::NAN),
        sma(closes,30).unwrap_or(f64::NAN),
        rsi(closes,14).unwrap_or(f64::NAN),
        dif.unwrap_or(f64::NAN), dea.unwrap_or(f64::NAN), hist.unwrap_or(f64::NAN),
        kk.unwrap_or(f64::NAN), kd.unwrap_or(f64::NAN),
    ]
}

/// C ABI for Python ctypes. Returns 0 on success; nonzero means invalid arguments.
#[no_mangle]
pub unsafe extern "C" fn mklab_indicators_compute(
    closes_ptr:*const f64, highs_ptr:*const f64, lows_ptr:*const f64,
    len:usize, output_ptr:*mut f64
)->i32 {
    if closes_ptr.is_null() || highs_ptr.is_null() || lows_ptr.is_null() || output_ptr.is_null() { return 1; }
    let closes=slice::from_raw_parts(closes_ptr,len);
    let highs=slice::from_raw_parts(highs_ptr,len);
    let lows=slice::from_raw_parts(lows_ptr,len);
    if highs.len()!=closes.len() || lows.len()!=closes.len() { return 2; }
    let result=calculate(closes,highs,lows);
    std::ptr::copy_nonoverlapping(result.as_ptr(),output_ptr,10);
    0
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn sma_short_history_is_none(){assert_eq!(sma(&[1.0,2.0],5),None);}
    #[test] fn flat_rsi_matches_python_semantics(){assert_eq!(rsi(&vec![10.0;20],14),Some(100.0));}
    #[test] fn short_macd_is_null(){assert_eq!(macd(&vec![1.0;34]),(None,None,None));}
    #[test] fn flat_kd_is_neutral(){let x=vec![10.0;12];assert_eq!(kd(&x,&x,&x,9),(Some(50.0),Some(50.0)));}
    #[test] fn output_has_fixed_field_count(){assert_eq!(calculate(&vec![1.0;40],&vec![1.0;40],&vec![1.0;40]).len(),10);}
}
