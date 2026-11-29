"""
Versioned scholarship scheme rulebook.

This is the *built-in default* ruleset. In production the active ruleset is
read from DynamoDB (`PramaanData`, pk=RULESET, sk=ACTIVE) so that officials can
publish a new version (e.g. a revised income ceiling) without a code deploy.
If DynamoDB is unreachable, the engine falls back to this file, so an audit
never fails because of a config read.
"""

RULESET_VERSION = "2026.11-r3"

# Financial year that a fresh income / caste certificate must carry.
CURRENT_FY = "2026-27"

# NSP upload ceiling per document, in bytes.
NSP_MAX_UPLOAD_BYTES = 200 * 1024

# Minimum acceptable legibility score from extraction.
MIN_LEGIBILITY = 0.70

# RBI small-account / BSBDA balance ceiling used for PMJDY basic accounts.
SMALL_ACCOUNT_BALANCE_CEILING_INR = 50_000

# Accounts inactive for longer than this are treated as dormant by banks,
# which makes PFMS credits bounce.
DORMANCY_MONTHS = 12
PRE_DORMANCY_MONTHS = 6

SCHEMES = {
    "PM_USP_CSSS": {
        "id": "PM_USP_CSSS",
        "name": "PM-USP Central Sector Scheme of Scholarship",
        "short": "PM-USP CSSS",
        "portal": "NSP",
        "ministry": "Ministry of Education (Dept. of Higher Education)",
        "income_limit_inr": 450_000,
        "max_annual_payout_inr": 20_000,
        "gender_required": None,
    },
    "POST_MATRIC_SC_ST_OBC": {
        "id": "POST_MATRIC_SC_ST_OBC",
        "name": "Post-Matric Scholarship for SC/ST/OBC (State/NSP)",
        "short": "Post-Matric SC/ST/OBC",
        "portal": "NSP / State",
        "ministry": "Ministry of Social Justice & Empowerment / Tribal Affairs",
        "income_limit_inr": 250_000,
        "max_annual_payout_inr": 60_000,
        "gender_required": None,
    },
    "AICTE_PRAGATI_SAKSHAM": {
        "id": "AICTE_PRAGATI_SAKSHAM",
        "name": "AICTE Pragati (Girls) / Saksham (Specially-abled)",
        "short": "AICTE Pragati/Saksham",
        "portal": "NSP",
        "ministry": "AICTE, Ministry of Education",
        "income_limit_inr": 800_000,
        "max_annual_payout_inr": 50_000,
        "gender_required": None,
    },
    "STATE_MERIT": {
        "id": "STATE_MERIT",
        "name": "State Government Merit Scholarship (State Portal)",
        "short": "State Merit",
        "portal": "State",
        "ministry": "State Higher Education Department",
        "income_limit_inr": 250_000,
        "max_annual_payout_inr": 10_000,
        "gender_required": None,
        "selectable_as_primary": False,
    },
}

# Pairs of schemes whose simultaneous application triggers duplicate-drawal
# debarment. Order does not matter.
EXCLUSIVITY_CONFLICTS = [
    {
        "pair": ["PM_USP_CSSS", "POST_MATRIC_SC_ST_OBC"],
        "reason": "NSP permits only one scholarship per student per academic year; "
                  "duplicate applications are rejected at L1/L2 de-duplication.",
    },
    {
        "pair": ["PM_USP_CSSS", "AICTE_PRAGATI_SAKSHAM"],
        "reason": "Both are NSP central schemes; a student may avail only one "
                  "scholarship in a given academic year.",
    },
    {
        "pair": ["POST_MATRIC_SC_ST_OBC", "AICTE_PRAGATI_SAKSHAM"],
        "reason": "NSP Aadhaar-based de-duplication blocks two central scholarships "
                  "for the same course year.",
    },
    {
        "pair": ["POST_MATRIC_SC_ST_OBC", "STATE_MERIT"],
        "reason": "Post-Matric and State Merit fund the same course year; State welfare "
                  "departments debar duplicate drawal.",
    },
    {
        "pair": ["PM_USP_CSSS", "STATE_MERIT"],
        "reason": "CSSS guidelines make students already availing another "
                  "scholarship for the same course ineligible.",
    },
]

# Deterministic penalties (points deducted from 100).
PENALTIES = {
    "RULE_01_UIDAI_ANCHOR_NAME_DRIFT": {"FAIL": 28, "WARN": 14},
    "RULE_02_DOB_AND_TURNING_18_OTR_LOCK": {"FAIL": 20, "WARN": 20},
    "RULE_03_PFMS_AND_NPCI_MAPPER_AUDIT": {"FAIL": 30, "WARN": 12},
    "RULE_04_CERT_FY_2026_27_AND_CEILING": {"FAIL": 22, "WARN": 11},
    "RULE_05_NSP_200KB_AND_LEGIBILITY_GATE": {"FAIL": 10, "WARN": 10},
    "RULE_06_MUTUALLY_EXCLUSIVE_SCHEME_GUARD": {"FAIL": 15, "WARN": 8},
}

# Advisories never change a rule's status; each deducts a small fixed amount.
ADVISORY_PENALTY = 2


def default_ruleset() -> dict:
    return {
        "version": RULESET_VERSION,
        "current_fy": CURRENT_FY,
        "nsp_max_upload_bytes": NSP_MAX_UPLOAD_BYTES,
        "min_legibility": MIN_LEGIBILITY,
        "small_account_balance_ceiling_inr": SMALL_ACCOUNT_BALANCE_CEILING_INR,
        "dormancy_months": DORMANCY_MONTHS,
        "pre_dormancy_months": PRE_DORMANCY_MONTHS,
        "schemes": SCHEMES,
        "exclusivity_conflicts": EXCLUSIVITY_CONFLICTS,
        "penalties": PENALTIES,
        "advisory_penalty": ADVISORY_PENALTY,
    }
