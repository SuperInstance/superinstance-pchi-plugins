use constraint_theory_core::backtracking::solve_bt_fc;
use pchi_constraint_compiler::{analyze, emit::compile, preflight::*, spec::Spec};
use primeswarm_pchi::{only_lang, PCHIConductor};
use serde_json::{json, Value};

const VENUE: &str = include_str!("../examples/venue.toml");
const VARS: &str = r#"
[[variable]]
name = "x"
path = "rig.x"
[[variable]]
name = "y"
path = "rig.y"
[[variable]]
name = "entering"
path = "show.entering"
values = ["A", "B"]
[[variable]]
name = "l"
path = "readiness.lasers"
[[variable]]
name = "v"
path = "readiness.visuals"
"#;

fn inv(id: &str, when: &str, require: &str) -> String {
    let when = if when.is_empty() { String::new() } else { format!("when = '{when}'\n") };
    format!("[[invariant]]\nid = '{id}'\n{when}require = '{require}'\nmessage = 'broken {id}'\n")
}
fn build(body: &str) -> anyhow::Result<pchi_constraint_compiler::emit::Compiled> {
    compile(&format!("{VARS}{body}"))
}
fn fails(body: &str, want: &str) {
    let e = format!("{:#}", build(body).err().unwrap_or_else(|| panic!("should not compile: {body}")));
    assert!(e.contains(want), "{e}");
}
fn msg(kind: &str, payload: &str, data: Value) -> Vec<u8> {
    json!({"version": "2.0.0", "type": kind, "source_id": "t", "timestamp": 0.0,
        "pir_invariants": {"equilibrium_check": {"residual": 0.0, "precision": 1e-12, "sign_sequence": []}, "coherence_gap": 0.0, "curvature_signature": "0", "residual": 0.0},
        "payload": {"payloadType": payload, "data": data}}).to_string().into_bytes()
}
fn control(target: &str, param: &str, v: f64) -> Vec<u8> {
    msg("control_parameter", "control_parameter", json!({"target_id": target, "parameter": param, "value": v}))
}

#[test]
fn the_example_compiles_cleanly_and_maps_rules_back_to_invariants() {
    let c = compile(VENUE).unwrap();
    assert_eq!(c.warnings, Vec::<String>::new());
    let f = only_lang::parse(&c.text).unwrap();
    // speed has two ends; not(lasers ready and visuals ok) is two ways to fail
    assert_eq!(f.rules.len(), 7);
    assert_eq!(c.map["rules"]["rule_1"]["invariant"], "curl-limit");
    assert_eq!(c.map["rules"]["rule_6"]["transition"], true);
}

#[tokio::test]
async fn the_conductor_loads_and_enforces_the_compiled_file() {
    let dir = tempfile::tempdir().unwrap();
    let p = |n: &str| dir.path().join(n).to_str().unwrap().to_string();
    std::fs::write(p("r.only-pchi"), compile(VENUE).unwrap().text).unwrap();
    let c = PCHIConductor::with_rules_file(1e-12, &p("r.only-pchi"), &p("k"), &p("l")).unwrap();
    let send = |b: Vec<u8>| c.process_message(serde_json::from_slice(&b).unwrap());
    let show = |d: Value| msg("show_state", "show_state", d);

    assert!(send(control("strobe", "rate_hz", 3.0)).await.is_ok());
    assert!(send(control("strobe", "rate_hz", 3.1)).await.unwrap_err().to_string().contains("3 Hz"));
    let finale = json!({"kind": "enter", "state": "FINALE", "next_state": null});
    assert!(send(show(finale.clone())).await.is_err(), "nobody has reported: silence must block");
    for d in ["lasers", "visuals"] {
        send(show(json!({"kind": "readiness", "department": d, "status": "ready", "detail": null}))).await.unwrap();
    }
    send(show(finale)).await.unwrap();
    assert_eq!(c.get_state().await.show.current(), Some("FINALE"));
}

#[test]
fn precedence_and_grouping_survive_a_language_without_them() {
    // compile() replays every distinguishable state through PCHI's evaluator, so compiling is the assertion.
    for r in ["x < 1 or y < 1 and x < 5", "(x < 1 or y < 1) and x < 5", "not (x < 1 and (y >= 2 or x == 0))", "x in [-1, 2.5] or y in {1, 2, 3}", "3 > x"] {
        build(&inv("i", "", r)).unwrap_or_else(|e| panic!("{r}: {e:#}"));
    }
    build(&inv("i", "entering == A", "l == v")).unwrap();
}

#[test]
fn contradictions_are_named_not_shipped() {
    let all = [inv("low", "", "x < 1"), inv("other", "", "y < 1"), inv("high", "", "x > 2")].concat();
    let e = format!("{:#}", build(&all).err().unwrap());
    assert!(e.contains("`low`") && e.contains("`high`") && !e.contains("`other`"), "{e}");
    fails(&[inv("p", "entering == A", "l == ready"), inv("q", "entering == A", "l != ready")].concat(), "never enter A");
}

#[test]
fn what_cannot_be_said_exactly_is_refused() {
    fails(&inv("i", "", "x < y"), "two live values");
    fails(&inv("i", "", "entering == A and x < 1"), "two invariants");
    fails(&inv("i", "entering == C", "l == ready"), "not a value");
    fails(&inv("i", "", "l < ready"), "cannot be compared");
    fails(&inv("i", "", "zz < 1"), "names no declared variable");
    fails(&inv("i", "", "x < 1 x"), "left over");
    fails("", "ungoverned");
    let e = compile("[[variable]]\nname='m'\npath='musical_context.tempo'\n[[invariant]]\nid='i'\nrequire='m < 1'\nmessage='x'").err().unwrap();
    assert!(format!("{e:#}").contains("never resolves"));
    fails("[[invariant]]\nid='i'\nrequire='x < 1'\nmessage='cue #4'", "starts a comment");
    let odd = |v: &str| compile(&format!("[[variable]]\nname='s'\npath='musical_context.section'\nvalues=['{v}']\n[[invariant]]\nid='i'\nrequire='s == \"{v}\"'\nmessage='x'"));
    assert!(odd("a==b").is_err() && odd("two  spaces").is_err() && odd("this and that").is_ok());
}

#[test]
fn surprises_in_how_pchi_evaluates_are_warned_about() {
    let w = |b: &str| build(b).unwrap().warnings.join("\n");
    assert!(w(&inv("i", "", "l == ready")).contains("only checked when some other message"));
    assert!(w(&(inv("i", "", "x < 1 or x >= 1") + &inv("j", "", "x < 1"))).contains("can never fire"));
}

#[test]
fn the_solver_agrees_with_brute_force() {
    let mut seed = 7u64;
    let mut r = |n: u64| {
        seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
        (seed >> 33) % n
    };
    let (mut sat, mut unsat) = (0, 0);
    for _ in 0..300 {
        let ops = ["<", "<=", ">", ">=", "==", "!="];
        let body: String = (0..2 + r(4)).map(|i| {
            let mut t = || format!("{} {} {}", ["x", "y"][r(2) as usize], ops[r(6) as usize], r(3));
            let (a, b) = (t(), t());
            inv(&format!("i{i}"), "", &if i % 2 == 0 { a } else { format!("{a} or {b}") })
        }).collect();
        let Ok(spec) = Spec::parse(&format!("{VARS}{body}")) else { continue };
        let items: Vec<_> = spec.items.iter().collect();
        let p = analyze::problem(&spec, &items, None);
        let total: usize = p.variables.iter().map(|v| v.domain.len()).product();
        let brute = (0..total).any(|mut k| {
            let a = p.variables.iter().enumerate().map(|(i, v)| { let x = v.domain[k % v.domain.len()]; k /= v.domain.len(); (i, x) }).collect();
            p.is_satisfied(&a)
        });
        assert_eq!(solve_bt_fc(&p).is_some(), brute, "{body}");
        if brute { sat += 1 } else { unsat += 1 }
    }
    assert!(sat > 20 && unsat > 20, "{sat} {unsat}");
}

#[test]
fn preflight_holds_back_what_the_conductor_would_only_complain_about() {
    let mut g = Gate::new(&compile(VENUE).unwrap().text).unwrap();
    assert_eq!(g.check(&control("strobe", "rate_hz", 2.0)), Verdict::Forward);
    assert!(matches!(g.check(&control("strobe", "rate_hz", 9.0)), Verdict::Denied(m) if m.contains("3 Hz")));
    assert_eq!(g.check(&control("other", "p", 1.0)), Verdict::Forward, "a refused value must not linger and block others");
    assert!(matches!(g.check(b"junk"), Verdict::Malformed(_)));
    assert!(matches!(g.check(&msg("musical_context", "musical_context", json!({"bpm": 900.0, "beat": 1, "kick": true, "snare": false, "section": ""}))), Verdict::Malformed(_)));
    assert!(matches!(g.check(&msg("control_parameter", "musical_context", json!({"bpm": 90.0, "beat": 1, "kick": true, "snare": false, "section": ""}))), Verdict::Malformed(_)));
    assert_eq!(g.check(&msg("show_state", "show_state", json!({"kind": "enter", "state": "FINALE", "next_state": null}))), Verdict::Forward);
}

/// Pins the upstream behaviour preflight exists for. If this fails, PCHI now blocks denied values and preflight is optional.
#[tokio::test]
async fn upstream_a_denied_value_is_still_applied() {
    let dir = tempfile::tempdir().unwrap();
    let p = |n: &str| dir.path().join(n).to_str().unwrap().to_string();
    std::fs::write(p("r"), compile(VENUE).unwrap().text).unwrap();
    let c = PCHIConductor::with_rules_file(1e-12, &p("r"), &p("k"), &p("l")).unwrap();
    assert!(c.process_message(serde_json::from_slice(&control("strobe", "rate_hz", 9.0)).unwrap()).await.is_err());
    assert_eq!(c.get_state().await.get_control_parameter("strobe.rate_hz"), Some(9.0));
}
