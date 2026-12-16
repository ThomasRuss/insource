use calc::{eval, eval_with, ErrorKind};
use std::collections::HashMap;

fn ok(s: &str) -> f64 { eval(s).unwrap_or_else(|e| panic!("{s}: {e:?}")) }
fn err(s: &str) -> (ErrorKind, usize) { let e = eval(s).expect_err(s); (e.kind, e.pos) }

#[test]
fn arithmetic_and_precedence() {
    assert_eq!(ok("1 + 2 * 3"), 7.0);
    assert_eq!(ok("(1 + 2) * 3"), 9.0);
    assert_eq!(ok("10 - 4 - 3"), 3.0);
    assert_eq!(ok("2 ^ 3 ^ 2"), 512.0);
    assert_eq!(ok("-2^2"), -4.0);
    assert_eq!(ok("2^-1"), 0.5);
    assert_eq!(ok("--3"), 3.0);
    assert_eq!(ok("7 % 4 * 2"), 6.0);
    assert_eq!(ok(" .5 + 1e3 + 2.5E-2 "), 1000.525);
}

#[test]
fn functions_and_vars() {
    assert_eq!(ok("sqrt(16) + abs(-2)"), 6.0);
    assert_eq!(ok("max(1, 7, 3) - min(4)"), 3.0);
    let mut v = HashMap::new(); v.insert("x".to_string(), 3.0); v.insert("rate_2".to_string(), 0.5);
    assert_eq!(eval_with("x^2 * rate_2", &v).unwrap(), 4.5);
}

#[test]
fn errors() {
    assert_eq!(err(""), (ErrorKind::UnexpectedEnd, 0));
    assert_eq!(err("1 +"), (ErrorKind::UnexpectedEnd, 3));
    assert_eq!(err("2 3"), (ErrorKind::UnexpectedChar, 2));
    assert_eq!(err("*2"), (ErrorKind::UnexpectedChar, 0));
    assert_eq!(err("1 + $"), (ErrorKind::UnexpectedChar, 4));
    assert_eq!(err("(1 + 2"), (ErrorKind::UnmatchedParen, 0));
    assert_eq!(err("1 + 2)"), (ErrorKind::UnmatchedParen, 5));
    assert_eq!(err("4 / (2 - 2)"), (ErrorKind::DivisionByZero, 2));
    assert_eq!(err("5 % 0"), (ErrorKind::DivisionByZero, 2));
    assert_eq!(err("1 + y"), (ErrorKind::UnknownName, 4));
    assert_eq!(err("foo(1)"), (ErrorKind::UnknownName, 0));
    assert_eq!(err("2 * sqrt(1, 2)"), (ErrorKind::WrongArgCount, 4));
    assert_eq!(err("min()"), (ErrorKind::WrongArgCount, 0));
}
