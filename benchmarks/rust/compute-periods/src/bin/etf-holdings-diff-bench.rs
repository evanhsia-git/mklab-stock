use std::{collections::BTreeMap,env,fs,time::Instant};

#[derive(Clone)] struct Stock { name:String, weight:f64, shares:Option<i64> }
#[derive(Default)] struct Pair { old:BTreeMap<String,Stock>, new:BTreeMap<String,Stock> }
type Output=BTreeMap<String,serde_placeholder::Never>;
mod serde_placeholder { pub type Never = (); }

fn esc(s:&str)->String { let mut o=String::from("\""); for c in s.chars(){match c {'"' => o.push_str("\\\""), '\\' => o.push_str("\\\\"), '\n'=>o.push_str("\\n"), '\r'=>o.push_str("\\r"), '\t'=>o.push_str("\\t"), c if c<' '=>o.push(' '), c=>o.push(c)}} o.push('"'); o }
fn num(v:f64)->String { if v.is_finite(){format!("{:?}",v)}else{"null".into()} }
fn bankers_round(x:f64)->i64 { let lo=x.floor(); let f=x-lo; if f<0.5 {lo as i64} else if f>0.5 {(lo+1.0) as i64} else if (lo as i64)%2==0 {lo as i64} else {(lo+1.0) as i64} }
fn diff(p:&Pair)->String {
 let mut ratios=Vec::new();
 for (c,n) in &p.new { if let Some(o)=p.old.get(c) { if let (Some(a),Some(b))=(o.shares,n.shares) {if a>0&&b>0 {ratios.push(b as f64/a as f64)}}}}
 let common=ratios.len(); ratios.sort_by(|a,b|a.total_cmp(b));
 let scale=if common<3 {None} else if common%2==1 {Some(ratios[common/2])} else {Some((ratios[common/2-1]+ratios[common/2])/2.0)};
 let quality=if common>=3 && scale.map(|s|s>=0.2&&s<=5.0).unwrap_or(false) {"ok"} else {"insufficient_scale"};
 let mut all=BTreeMap::new(); for (c,s) in &p.old {all.insert(c.clone(),s.shares.is_some());} for (c,s) in &p.new {all.insert(c.clone(),all.get(c).copied().unwrap_or(true)&&s.shares.is_some());}
 let has_shares=all.values().all(|v|*v);
 let added:Vec<String>=p.new.keys().filter(|c|!p.old.contains_key(*c)).cloned().collect();
 let removed:Vec<String>=p.old.keys().filter(|c|!p.new.contains_key(*c)).cloned().collect();
 let mut events:Vec<(i64,String,String,f64,f64,f64,i64,i64,i64,&'static str)>=Vec::new();
 if has_shares && quality=="ok" {
  for (c,n) in &p.new { if let Some(o)=p.old.get(c) { if let (Some(s1),Some(s2),Some(sc))=(o.shares,n.shares,scale) {if s1!=0&&s2!=0 {
   let adj=s2 as f64/(s1 as f64*sc)-1.0; let dw=n.weight-o.weight;
   if adj>=0.05&&dw>=0.1 {events.push((bankers_round((s2 as f64)-(s1 as f64*sc)),c.clone(),n.name.clone(),o.weight,n.weight,dw,s1,s2,bankers_round((s2 as f64)-(s1 as f64*sc)),"INCREASE"));}
   else if adj<=-0.05&&dw<=-0.1 {events.push((bankers_round((s2 as f64)-(s1 as f64*sc)),c.clone(),n.name.clone(),o.weight,n.weight,dw,s1,s2,bankers_round((s2 as f64)-(s1 as f64*sc)),"DECREASE"));}
  }}}}
 }
 events.sort_by(|a,b|b.0.abs().cmp(&a.0.abs()));
 let added_json=added.iter().map(|x|esc(x)).collect::<Vec<_>>().join(",");
 let removed_json=removed.iter().map(|x|esc(x)).collect::<Vec<_>>().join(",");
 let event_json=events.iter().map(|e|format!("[{},{},{},{},{},{},{},{},{}]",esc(e.9),esc(&e.1),esc(&e.2),num(e.3),num(e.4),num(e.5),e.6,e.7,e.8)).collect::<Vec<_>>().join(",");
 let scale_json=scale.map(num).unwrap_or("null".into());
 format!("{{\"added\":[{}],\"removed\":[{}],\"events\":[{}],\"scale\":{},\"common_count\":{},\"quality\":{},\"has_shares\":{},\"old_count\":{},\"new_count\":{}}}",added_json,removed_json,event_json,scale_json,common,esc(quality),has_shares,p.old.len(),p.new.len())
}
fn arg(a:&[String],k:&str,d:usize)->usize {a.windows(2).find(|p|p[0]==k).and_then(|p|p[1].parse().ok()).unwrap_or(d)}
fn main()->Result<(),Box<dyn std::error::Error>> {
 let a:Vec<String>=env::args().collect(); let path=a.windows(2).find(|p|p[0]=="--input").map(|p|p[1].clone()).ok_or("missing --input")?;
 let iterations=arg(&a,"--iterations",3);let warmups=arg(&a,"--warmups",2);let rounds=arg(&a,"--rounds",7);
 let raw=fs::read_to_string(path)?; let mut pairs:BTreeMap<String,Pair>=BTreeMap::new();
 for line in raw.lines(){let f:Vec<&str>=line.splitn(6,'\t').collect();if f.len()!=6{return Err("invalid TSV row".into())}
  let shares=if f[5].is_empty(){None}else{Some(f[5].parse::<i64>()?)};
  let stock=Stock{name:f[3].into(),weight:f[4].parse()?,shares};
  let p=pairs.entry(f[0].into()).or_default(); if f[1]=="old"{p.old.insert(f[2].into(),stock);}else if f[1]=="new"{p.new.insert(f[2].into(),stock);}else{return Err("invalid side".into())}
 }
 if pairs.is_empty(){return Err("empty input".into())}
 let calc=||->BTreeMap<String,String>{pairs.iter().map(|(k,p)|(k.clone(),diff(p))).collect()};
 for _ in 0..warmups {for _ in 0..iterations{let _=calc();}}
 let mut samples=Vec::new();let mut result=BTreeMap::new();
 for _ in 0..rounds{let t=Instant::now();for _ in 0..iterations{result=calc();}samples.push(t.elapsed().as_secs_f64());}
 let mut sorted=samples.clone();sorted.sort_by(|a,b|a.total_cmp(b));let med=if sorted.len()%2==1{sorted[sorted.len()/2]}else{(sorted[sorted.len()/2-1]+sorted[sorted.len()/2])/2.0};
 let output=format!("{{{}}}",result.iter().map(|(k,v)|format!("{}:{}",esc(k),v)).collect::<Vec<_>>().join(","));
 let walls=samples.iter().map(|v|format!("{:.9}",v)).collect::<Vec<_>>().join(",");
 let count=iterations*pairs.len();
 let rss=fs::read_to_string("/proc/self/status").ok().and_then(|s|s.lines().find_map(|l|l.strip_prefix("VmHWM:").and_then(|r|r.split_whitespace().next()).and_then(|v|v.parse::<u64>().ok()).map(|v|v*1024))).map(|v|v.to_string()).unwrap_or("null".into());
 println!("{{\"measurement\":{{\"iterations_per_round\":{},\"warmup_rounds\":{},\"measured_rounds\":{},\"pair_calculations_per_round\":{},\"wall_seconds\":[{}],\"wall_median_seconds\":{:.9},\"wall_min_seconds\":{:.9},\"wall_max_seconds\":{:.9},\"pairs_per_second\":{:.6},\"peak_rss_bytes\":{}}},\"output\":{}}}",iterations,warmups,rounds,count,walls,med,sorted[0],sorted[sorted.len()-1],count as f64/med,rss,output);
 Ok(())
}
#[cfg(test)] mod tests {
 use super::*;
 #[test] fn banker_rounding_matches_python(){assert_eq!(bankers_round(2.5),2);assert_eq!(bankers_round(3.5),4);assert_eq!(bankers_round(-2.5),-2);}
 #[test] fn median_even_is_average(){let mut x=vec![1.0,2.0,3.0,4.0];x.sort_by(|a,b|a.total_cmp(b));assert_eq!((x[1]+x[2])/2.0,2.5);}
 #[test] fn empty_common_is_insufficient(){let p=Pair::default();let out=diff(&p);assert!(out.contains("\"common_count\":0"));assert!(out.contains("\"insufficient_scale\""));}
}
