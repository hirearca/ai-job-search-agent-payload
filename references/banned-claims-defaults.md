# Banned-Claims Defaults

Production ships a banned-claim list (their BANNED + lint patterns) that the
tailor can never claim, checked twice per render on the raw HTML and a
tag-stripped copy so markup cannot hide a match. This is the generalized
buyer version. During setup, the buyer DELETES every pattern that is true
for them and ADDS their own never-claims. What remains is their personal
never-claim list, checked by `check-banned` (on wording lines) and
`check-banned-render` (on the final render).

Why this exists: a resume tailor that "improves" wording will invent
impressive-sounding claims ("led a team of 50", "drove $10M in savings")
unless a mechanical gate forbids them. The banned list is the buyer's
personal red line. It is checked mechanically, not by judgment.

## How to use

1. Read every pattern below. If it is TRUE for you, delete it. If it might
   ever be untrue for a role you apply to, keep it.
2. Add your own: anything you have never done, never owned, never been
   certified in. Be specific ("managed a team of 20+" not "leadership").
3. Save the result as your banned-claims file. The gate accepts
   `{"banned": [...], "banned_regex": [...]}` or a bare JSON list.

## Machine-readable defaults

```json
{
  "banned": [],
  "banned_regex": [
    "\\b(led|managed|built|grew)\\s+a\\s+team\\s+of\\s+\\d+",
    "\\b(owned|drove|delivered)\\s+\\$\\d",
    "\\b(slashed|cut|reduced)\\s+(costs?|expenses?)\\s+by\\s+\\d+\\s*%",
    "\\b(cpa|cma|cfa|acca|cima)\\b",
    "\\b(p\\.eng|pmp|cscp|cphr)\\b",
    "\\b(mba|master'?s\\s+degree|phd)\\b",
    "\\bnative\\s+(french|spanish|mandarin)\\b",
    "\\bsecurity\\s+clearance\\b",
    "\\bex-big\\s*(4|four)\\b",
    "\\b(ipo|acquisition|merger)\\s+experience\\b"
  ]
}
```

## What each pattern catches

- Team-size inflation: "led a team of 40" when you never managed.
- Money claims: "drove $5M in revenue" with no proof.
- Cost-cut percentages: "cut costs by 30%" with no evidence.
- Credentials: CPA, CMA, CFA, ACCA, CIMA, P.Eng, PMP, CSCP, CPHR.
- Degrees: MBA, masters, PhD named as held.
- Language fluency: "native French" and friends.
- Security clearance: claimed without holding one.
- Prestige markers: "ex-Big 4", IPO or M&A experience.

Delete what is true. Keep what is not. Add what is yours.
