//! A gate in front of the conductor's UDP port.
//!
//! PCHI's own `deny` on a control message is a verdict, not a block: `process_message` stores the value first and
//! evaluates afterwards, so the refused value stays in the scene (transitions are the exception, they are judged
//! before they are applied). A sender pointed here instead has the message tried on a copy of the state, and one that
//! would be denied never reaches the conductor.
//!
//! `show_state` is checked for shape and passed on: the conductor gates it properly, and only it has the whole picture
//! of readiness.

use anyhow::{Context, Result};
use pchi_schema::{MessageType, PCHIMessage, Payload};
use primeswarm_pchi::only_lang::{self, Action, RuleFile};
use primeswarm_pchi::state::{ArtistTracking, MusicalContext};
use primeswarm_pchi::SceneState;
use std::net::{SocketAddr, UdpSocket};

pub struct Gate {
    rules: RuleFile,
    state: SceneState,
}

#[derive(Debug, PartialEq)]
pub enum Verdict {
    Forward,
    Malformed(String),
    Denied(String),
}

impl Gate {
    pub fn new(source: &str) -> Result<Gate> {
        Ok(Gate { rules: only_lang::parse(source).map_err(|e| anyhow::anyhow!("{e}"))?, state: SceneState::new() })
    }

    pub fn check(&mut self, packet: &[u8]) -> Verdict {
        let msg: PCHIMessage = match serde_json::from_slice(packet) {
            Ok(m) => m,
            Err(e) => return Verdict::Malformed(format!("not a PCHI message: {e}")),
        };
        if let Err(e) = msg.validate() {
            return Verdict::Malformed(e.to_string());
        }
        if matches!(msg.message_type, MessageType::ShowState | MessageType::Heartbeat | MessageType::GovernanceEvent) {
            return Verdict::Forward;
        }
        // Mirrors the state changes in PCHIConductor::process_message.
        let mut next = self.state.clone();
        match (&msg.message_type, msg.payload) {
            (MessageType::SceneUpdate, Payload::SceneUpdate(d)) => d.objects.into_iter().for_each(|o| next.update_object(o.id, o.transform.position)),
            (MessageType::ControlParameter, Payload::ControlParameter(d)) => {
                if let Some(v) = d.value.as_f64() {
                    next.set_control_parameter(format!("{}.{}", d.target_id, d.parameter), v);
                }
            }
            (MessageType::MusicalContext, Payload::MusicalContext(d)) => next.update_musical_context(MusicalContext { bpm: d.bpm, beat: d.beat, kick: d.kick, snare: d.snare, section: d.section }),
            (MessageType::ArtistTracking, Payload::ArtistTracking(d)) => next.update_artist_tracking(ArtistTracking { artist_id: d.artist_id, position: d.transform.position, velocity: d.velocity }),
            _ => return Verdict::Malformed("the message type and its payloadType disagree: the conductor would ignore it".into()),
        }
        next.update_equilibrium_status(1e-12);
        for rule in self.rules.rules.iter().filter(|r| !only_lang::is_transition_rule(r)) {
            let deny = rule.actions.iter().find_map(|a| if let Action::Deny(m) = a { Some(m) } else { None });
            if let Some(m) = deny.filter(|_| only_lang::eval_condition(&rule.condition, &next)) {
                return Verdict::Denied(m.clone());
            }
        }
        self.state = next;
        Verdict::Forward
    }
}

pub fn serve(mut gate: Gate, listen: SocketAddr, forward: SocketAddr) -> Result<()> {
    let sock = UdpSocket::bind(listen).with_context(|| format!("listening on {listen}"))?;
    let out = UdpSocket::bind(if forward.is_ipv4() { "0.0.0.0:0" } else { "[::]:0" })?;
    eprintln!("preflight: {} -> {forward}", sock.local_addr()?);
    let mut buf = vec![0u8; 65536];
    loop {
        // A send to a closed port can surface here as an error on a later receive; it says nothing about this socket.
        let Ok((n, from)) = sock.recv_from(&mut buf) else { continue };
        match gate.check(&buf[..n]) {
            Verdict::Forward => {
                if let Err(e) = out.send_to(&buf[..n], forward) {
                    eprintln!("preflight: could not forward to {forward}: {e}");
                }
            }
            v => println!("{}", serde_json::json!({"from": from.to_string(), "verdict": if matches!(v, Verdict::Denied(_)) { "denied" } else { "malformed" }, "reason": match v { Verdict::Denied(r) | Verdict::Malformed(r) => r, _ => unreachable!() }})),
        }
    }
}
