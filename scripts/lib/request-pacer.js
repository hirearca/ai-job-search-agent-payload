// request-pacer.js — rolling-window request pacing for the Adzuna personal tier.
// Limits: 25/min, 250/day, 1,000/week, 2,500/month.
// State persists in a JSON file so limits survive across runs.
// On exhaustion it returns when to retry; it never throws away the caller's place.
//
// Usage:
//   const { Pacer } = require('./request-pacer.js');
//   const pacer = new Pacer('/path/to/state.json');
//   const r = pacer.reserve(36);          // plan a 36-call scan
//   if (!r.ok) { /* wait r.retryAfterMs, then reserve again */ }
//   ... run the calls ...
//   pacer.commit(r.ticket, 36);           // record actual calls made

const fs = require('fs');

const LIMITS = [
  { name: 'minute', windowMs: 60 * 1000, max: 25 },
  { name: 'day', windowMs: 24 * 60 * 60 * 1000, max: 250 },
  { name: 'week', windowMs: 7 * 24 * 60 * 60 * 1000, max: 1000 },
  { name: 'month', windowMs: 30 * 24 * 60 * 60 * 1000, max: 2500 },
];

class Pacer {
  constructor(statePath) {
    this.statePath = statePath;
    this.calls = [];
    this._load();
  }

  _load() {
    try {
      const raw = fs.readFileSync(this.statePath, 'utf8');
      const data = JSON.parse(raw);
      if (Array.isArray(data.calls)) this.calls = data.calls.filter(t => typeof t === 'number');
    } catch {
      this.calls = [];
    }
    this._prune(Date.now());
  }

  _save() {
    try {
      fs.writeFileSync(this.statePath, JSON.stringify({ calls: this.calls }), 'utf8');
    } catch { /* pacing must never crash the run */ }
  }

  _prune(now) {
    const oldest = LIMITS[LIMITS.length - 1].windowMs;
    this.calls = this.calls.filter(t => now - t < oldest);
  }

  // How many calls are currently counted inside each window.
  usage(now = Date.now()) {
    this._prune(now);
    const out = {};
    for (const l of LIMITS) {
      out[l.name] = this.calls.filter(t => now - t < l.windowMs).length;
    }
    return out;
  }

  // Reserve n calls. Returns { ok: true, ticket } or { ok: false, retryAfterMs, limitingWindow }.
  reserve(n, now = Date.now()) {
    this._prune(now);
    for (const l of LIMITS) {
      const used = this.calls.filter(t => now - t < l.windowMs).length;
      if (used + n > l.max) {
        const windowCalls = this.calls.filter(t => now - t < l.windowMs).sort((a, b) => a - b);
        // The call that must age out before n more fit:
        const freeing = windowCalls[used + n - l.max - 1] ?? windowCalls[0];
        const retryAfterMs = Math.max(0, (freeing + l.windowMs) - now);
        return { ok: false, retryAfterMs, limitingWindow: l.name, used, max: l.max };
      }
    }
    return { ok: true, ticket: { at: now, reserved: n } };
  }

  // Record calls actually made (may be fewer than reserved).
  commit(ticket, made, now = Date.now()) {
    const n = Math.max(0, Math.min(made, ticket.reserved));
    for (let i = 0; i < n; i++) this.calls.push(now);
    this._prune(now);
    this._save();
    return n;
  }

  // Record a single call without a reservation (simple path).
  hit(now = Date.now()) {
    this.calls.push(now);
    this._prune(now);
    this._save();
  }
}

module.exports = { Pacer, LIMITS };
