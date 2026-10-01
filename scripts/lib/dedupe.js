// dedupe.js — deterministic role dedupe for the job-sourcing skill.
// Identity precedence: employer requisition ID -> canonical ATS URL -> normalized source URL.
// Never merges on company + title alone.
//
// Usage:
//   const { dedupe } = require('./dedupe.js');
//   const { fresh, duplicates } = dedupe(newRoles, seenKeys);
//   // newRoles: [{ requisitionId, canonicalUrl, sourceUrl, ... }]
//   // seenKeys: Set or Array of identity keys from prior runs
//   // fresh: roles not seen before; duplicates: roles already seen

const TRACKING_PARAMS = new Set([
  'utm_source', 'utm_medium', 'utm_campaign', 'utm_term', 'utm_content',
  'gclid', 'fbclid', 'msclkid', 'mc_cid', 'mc_eid', 'igshid',
]);

function normalizeUrl(raw) {
  if (!raw) return '';
  try {
    const u = new URL(raw.trim());
    u.hash = '';
    for (const p of [...u.searchParams.keys()]) {
      if (TRACKING_PARAMS.has(p.toLowerCase()) || p.toLowerCase().startsWith('utm_')) {
        u.searchParams.delete(p);
      }
    }
    u.hostname = u.hostname.toLowerCase();
    let s = u.toString();
    if (s.endsWith('/') && u.pathname === '/') s = s.slice(0, -1);
    return s;
  } catch {
    return raw.trim().toLowerCase();
  }
}

// True when the URL looks like an employer's own ATS / careers page,
// not an aggregator redirect.
function isAtsUrl(raw) {
  if (!raw) return false;
  const host = (() => { try { return new URL(raw).hostname.toLowerCase(); } catch { return ''; } })();
  if (!host) return false;
  const aggregators = ['adzuna', 'indeed', 'linkedin', 'glassdoor', 'ziprecruiter', 'monster', 'simplyhired', 'jooble'];
  if (aggregators.some(a => host.includes(a))) return false;
  const atsHints = ['workday', 'greenhouse', 'lever', 'taleo', 'icims', 'smartrecruiters', 'ashby', 'careers', 'jobs'];
  return atsHints.some(h => host.includes(h) || raw.toLowerCase().includes(h));
}

// The identity key for a role. Empty string = no usable identity (keep, flag for review).
function identityKey(role) {
  const req = (role.requisitionId || '').trim();
  if (req) return 'req:' + req.toLowerCase();
  const canon = normalizeUrl(role.canonicalUrl || '');
  if (canon && isAtsUrl(role.canonicalUrl)) return 'ats:' + canon;
  const src = normalizeUrl(role.sourceUrl || role.canonicalUrl || '');
  if (src) return 'url:' + src;
  return '';
}

function dedupe(newRoles, seenKeys) {
  const seen = new Set(seenKeys || []);
  const fresh = [];
  const duplicates = [];
  for (const role of newRoles) {
    const key = identityKey(role);
    if (!key) {
      // No identity at all: keep it but flag it; never silently drop.
      fresh.push({ ...role, _dedupeNote: 'no-identity-key' });
      continue;
    }
    if (seen.has(key)) {
      duplicates.push(role);
    } else {
      seen.add(key);
      fresh.push(role);
    }
  }
  return { fresh, duplicates };
}

module.exports = { dedupe, identityKey, normalizeUrl, isAtsUrl };
