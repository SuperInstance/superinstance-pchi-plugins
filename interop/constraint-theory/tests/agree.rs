use constraint_theory_core::backtracking::solve_bt_fc;
use pchi_constraint_compiler::analyze::Problem;
use pchi_interop_constraint_theory::to_constraint_theory;

#[test]
fn both_solvers_agree() {
    let mut seed = 11u64;
    let mut r = |n: usize| {
        seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
        (seed >> 33) as usize % n
    };
    let (mut yes, mut no) = (0, 0);
    for _ in 0..2000 {
        let variables: Vec<_> = (0..2 + r(4)).map(|i| (format!("v{i}"), 1 + r(4))).collect();
        let clauses = (0..r(12)).map(|_| (0..1 + r(3)).map(|_| {
            let v = r(variables.len());
            (v, (0..variables[v].1).map(|_| r(3) == 0).collect())
        }).collect()).collect();
        let p = Problem { variables, clauses };
        let theirs = to_constraint_theory(&p).unwrap();
        match (p.solve(), solve_bt_fc(&theirs)) {
            (Some(a), Some(_)) => { assert!(p.is_satisfied(&a), "{p:?}"); yes += 1 }
            (None, None) => no += 1,
            (ours, theirs) => panic!("ours {ours:?}, theirs {}: {p:?}", theirs.is_some()),
        }
    }
    assert!(yes > 200 && no > 200, "{yes} {no}");
}
