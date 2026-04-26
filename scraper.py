#!/usr/bin/env python3
import argparse
import asyncio
import csv
import html
import importlib.util
import io
import json
import logging
import os
import random
import re
import signal
import subprocess
import sys
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterable
from urllib.error import HTTPError
from urllib.parse import parse_qs, quote_plus, unquote, urlparse
from urllib.request import Request, urlopen
from uuid import uuid4


def load_local_env_file() -> None:
    env_path = Path.cwd() / ".env"
    if not env_path.exists():
        return
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            if not key or key in os.environ:
                continue
            value = value.strip().strip('"').strip("'")
            os.environ[key] = value
    except Exception:
        return


load_local_env_file()


def ensure_dependencies() -> None:
    missing = []
    for package in ("playwright",):
        if importlib.util.find_spec(package) is None:
            missing.append(package)

    if not missing:
        return

    print(f"Instalando dependencias ausentes: {', '.join(missing)}", file=sys.stderr)
    subprocess.check_call([sys.executable, "-m", "pip", "install", *missing])
    subprocess.check_call([sys.executable, "-m", "playwright", "install", "chromium"])


ensure_dependencies()

from playwright.async_api import Browser, BrowserContext, Error, Page, TimeoutError, async_playwright


DEFAULT_SEARCH_TERMS = {
    "brasil": [
        "grupo whatsapp",
        "entre no grupo",
        "link do grupo",
        "comunidade whatsapp",
    ],
    "eua": [
        "grupo whatsapp",
        "grupo de whatsapp",
        "entre no grupo whatsapp",
        "link grupo whatsapp",
        "comunidade whatsapp",
    ],
}
SUPPORTED_SOURCES = ["ad_library", "facebook_groups", "facebook_marketplace", "google_dorks"]
DEFAULT_SOURCES = ["facebook_groups"]
GROUP_SEARCH_TERMS = [
    "chat.whatsapp.com",
    "wa.me",
]
GROUP_SECONDARY_SEARCH_TERMS = [
    "whatsapp",
    "grupo whatsapp",
    "whatsapp group",
    "link grupo",
]
US_HOTSPOT_CITIES = [
    "Miami",
    "Doral",
    "Hialeah",
    "Orlando",
    "Kissimmee",
    "Boston",
    "Framingham",
    "Quincy",
    "Brockton",
    "New York",
    "Newark",
    "Jersey City",
    "Union City",
    "Elizabeth",
    "Fort Lauderdale",
    "Pompano Beach",
    "Boca Raton",
    "Weston",
    "Los Angeles",
    "San Francisco",
    "San Jose",
    "Houston",
    "Dallas",
    "Atlanta",
    "Seattle",
    "Chicago",
    "San Diego",
    "Tampa",
    "Raleigh",
    "Washington DC",
    "Providence",
    "Cambridge",
]
US_STATE_CAPITALS = [
    "Montgomery", "Juneau", "Phoenix", "Little Rock", "Sacramento", "Denver",
    "Hartford", "Dover", "Tallahassee", "Atlanta", "Honolulu", "Boise",
    "Springfield", "Indianapolis", "Des Moines", "Topeka", "Frankfort",
    "Baton Rouge", "Augusta", "Annapolis", "Boston", "Lansing", "Saint Paul",
    "Jackson", "Jefferson City", "Helena", "Lincoln", "Carson City", "Concord",
    "Trenton", "Santa Fe", "Albany", "Raleigh", "Bismarck", "Columbus",
    "Oklahoma City", "Salem", "Harrisburg", "Providence", "Columbia",
    "Pierre", "Nashville", "Austin", "Salt Lake City", "Montpelier",
    "Richmond", "Olympia", "Charleston", "Madison", "Cheyenne",
]
US_COMMON_CITIES = [
    "Jacksonville",
    "Charlotte",
    "Cincinnati",
    "Cleveland",
    "Pittsburgh",
    "St Louis",
    "Saint Louis",
    "Nashville",
    "San Antonio",
    "Indianapolis",
    "Columbus",
    "Fort Worth",
    "El Paso",
    "Detroit",
    "Portland",
    "Las Vegas",
    "Memphis",
    "Baltimore",
    "Milwaukee",
    "Albuquerque",
    "Tucson",
    "Fresno",
    "Sacramento",
    "Long Beach",
    "Mesa",
    "Kansas City",
    "Virginia Beach",
    "Omaha",
    "Colorado Springs",
    "Raleigh",
    "Miami",
    "Orlando",
    "Boston",
    "New York",
    "Houston",
    "Dallas",
]
US_STATE_NAMES = [
    "Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado", "Connecticut", "Delaware",
    "Florida", "Georgia", "Hawaii", "Idaho", "Illinois", "Indiana", "Iowa", "Kansas", "Kentucky",
    "Louisiana", "Maine", "Maryland", "Massachusetts", "Michigan", "Minnesota", "Mississippi",
    "Missouri", "Montana", "Nebraska", "Nevada", "New Hampshire", "New Jersey", "New Mexico",
    "New York", "North Carolina", "North Dakota", "Ohio", "Oklahoma", "Oregon", "Pennsylvania",
    "Rhode Island", "South Carolina", "South Dakota", "Tennessee", "Texas", "Utah", "Vermont",
    "Virginia", "Washington", "West Virginia", "Wisconsin", "Wyoming",
]
US_CITY_EXPANSION_MAP = {
    "Miami": ["Miami", "Doral", "Hialeah", "Fort Lauderdale", "Pompano Beach", "Weston"],
    "Orlando": ["Orlando", "Kissimmee", "Tampa", "Lakeland"],
    "Boston": ["Boston", "Framingham", "Quincy", "Brockton", "Cambridge"],
    "New York": ["New York", "Newark", "Jersey City", "Elizabeth", "Union City"],
    "Los Angeles": ["Los Angeles", "Long Beach", "Anaheim", "San Diego"],
}
ALL_TARGET_CITIES = list(dict.fromkeys(US_HOTSPOT_CITIES + US_STATE_CAPITALS + US_COMMON_CITIES))
ALL_TARGET_REGIONS = list(dict.fromkeys(ALL_TARGET_CITIES + US_STATE_NAMES))
DEFAULT_LIMIT = 200
DEFAULT_TIMEOUT_MS = 18_000
FAST_GOTO_TIMEOUT_MS = 8_000
FAST_BODY_TIMEOUT_MS = 1_000
GROUP_GOTO_TIMEOUT_MS = 5_500
GROUP_GOTO_MAX_RETRIES = 1
MAX_RETRIES = 2
DIALOG_TIMEOUT_MS = 250
PAGE_LINK_TEXT_LIMIT = 240
PAGE_LINK_CONTEXT_LIMIT = 1200
BLOCKED_RESOURCE_TYPES = {"image", "media", "font"}
RESULTS_FILE = Path("results.csv")
RESULTS_HISTORY_FILE = Path("results_history.csv")
RESULTS_AI_FILE = Path("results_ai.csv")
ERRORS_FILE = Path("errors.log")
DATA_DIR = Path("data")
JOBS_DIR = DATA_DIR / "jobs"
SUPERVISOR_DIR = DATA_DIR / "supervisor"
OPTIMIZER_DIR = DATA_DIR / "optimizer"
EXPLORED_GROUPS_FILE = OPTIMIZER_DIR / "explored_groups.json"
VALID_GROUP_LIBRARY_FILE = OPTIMIZER_DIR / "valid_group_library.csv"
DEFAULT_PANEL_HOST = "0.0.0.0"
DEFAULT_PANEL_PORT = 8787
DEFAULT_SUPERVISOR_INTERVAL = 60
DEFAULT_SUPERVISOR_MAX_RUNNING_JOBS = 1
STALE_JOB_SECONDS = 300
STUCK_FINALIZATION_SECONDS = 180
LOW_YIELD_REPLACE_MIN_COMPLETED = 48
LOW_YIELD_REPLACE_MIN_ZERO_RATIO = 0.95
LOW_YIELD_REPLACE_MAX_UNIQUES = 3
REPEATED_DIAGNOSIS_ESCALATE_CYCLES = 3
REPEATED_LOW_YIELD_STOP_MIN_COMPLETED = 12
REPEATED_LOW_YIELD_STOP_MIN_ZERO_RATIO = 0.90
REPEATED_LOW_YIELD_STOP_MAX_UNIQUES = 6
GROUP_COOLDOWN_SECONDS = 3 * 24 * 60 * 60
GROUP_SUCCESS_COOLDOWN_SECONDS = 30 * 24 * 60 * 60
DEFAULT_TOP_K = {
    "facebook_groups": 10,
    "facebook_marketplace": 1,
    "google_dorks": 3,
    "ad_library": 1,
}
DEFAULT_MAX_CITIES = 20
DEFAULT_QUERY_CONCURRENCY = 6
DEFAULT_TERMS_PER_CITY = 12
MAX_TERMS_PER_SEARCH = 100
DEFAULT_GROUPS_PER_SEARCH = 10
FACEBOOK_GROUP_SEARCH_CANDIDATE_LIMIT = 28
FACEBOOK_GROUP_SEARCH_SCROLL_ROUNDS = 3
GROUP_FALLBACK_MIN_SCORE = 15.0
STOP_AFTER_FIRST_GROUP_HIT = False
INVITE_VALIDATION_CONCURRENCY = 4
INVITE_FAST_FETCH_TIMEOUT_SEC = 4
INVITE_PAGE_GOTO_TIMEOUT_MS = 6_000
INVITE_PAGE_BODY_TIMEOUT_MS = 1_500
MAX_AI_CITY_EXPLORATION_CALLS = 10
AI_CITY_EXPLORATION_TERMS = 16
MIN_RECALL_ANCHOR_TERMS = 4
MIN_AI_RANK_RULE_THRESHOLD = 20.0
MAX_AI_SCORE_BONUS = 30.0
AI_RANK_MAX_CANDIDATES = 2
AI_RANK_CONCURRENCY = 1
AI_RANK_RATE_LIMIT_BACKOFF_SEC = 15 * 60
MIN_GROUP_RULE_SCORE_TO_OPEN = 8.0
MIN_RECORDS_FOR_EARLY_STOP = 3
FB_GROUP_SEARCH_SETTLE_MS = 800
FB_GROUP_SEARCH_EMPTY_RETRIES = 2
REUSED_LIBRARY_RECORD_LIMIT = 4
NEGATIVE_AI_REASON_MARKERS = [
    "pouco provavel",
    "pouco provável",
    "baixa probabilidade",
    "low probability",
    "nao e especific",
    "não é específic",
    "not specific",
    "fora da cidade",
    "out of city",
]
SUPERVISOR_BACKLOG_FILE = SUPERVISOR_DIR / "backlog.json"
OPENAI_RANK_CACHE: dict[str, tuple[float, str]] = {}
OPENAI_RANK_RATE_LIMITED_UNTIL = 0.0
DEFAULT_BASE_TERMS = {
    "brasil": [
        "grupo whatsapp",
        "comunidade",
        "emprego",
        "moradia",
        "classificados",
        "servicos",
    ],
    "eua": [
        "grupo de brasileiros em",
        "comunidade brasileira em",
        "emprego para brasileiros em",
        "quarto para alugar em",
        "classificados brasileiros em",
        "servicos para brasileiros em",
        "moradia para brasileiros em",
        "apoio a imigrantes em",
        "mães brasileiras",
        "imigracao brasileiros",
        "estudantes brasileiros",
        "brazilian community in",
        "jobs for brazilians in",
    ],
}
RECALL_ANCHOR_TERMS = {
    "brasil": [
        "grupo whatsapp",
        "comunidade",
        "grupo de brasileiros em",
        "comunidade brasileira em",
    ],
    "eua": [
        "grupo de brasileiros em",
        "comunidade brasileira em",
        "brasileiros em",
        "brazilian community in",
        "grupo de whatsapp brasileiros em",
    ],
}
INVITE_INVALID_MARKERS = [
    "link reset",
    "invite link has been reset",
    "invite link was reset",
    "invite link is invalid",
    "link de convite foi redefinido",
    "link de convite invalido",
    "convite invalido",
    "este link foi redefinido",
    "não é mais válido",
    "nao e mais valido",
]
SEARCH_TERM_STOPWORDS = {
    "a",
    "al",
    "ao",
    "as",
    "at",
    "com",
    "da",
    "das",
    "de",
    "del",
    "do",
    "dos",
    "e",
    "em",
    "for",
    "la",
    "las",
    "na",
    "nas",
    "no",
    "nos",
    "of",
    "para",
    "por",
    "the",
    "y",
}
SEARCH_TERM_EQUIVALENTS = {
    "brazilians": "brazilian",
    "communities": "community",
    "grupos": "grupo",
    "maes": "mae",
}
CLUSTER_BASE_TERM_VARIANTS = {
    "community": [
        "grupo de brasileiros em",
        "comunidade brasileira em",
        "brasileiros em",
        "brazilian community in",
    ],
    "jobs": [
        "emprego para brasileiros em",
        "oportunidades para brasileiros em",
        "trabalho para brasileiros em",
        "jobs for brazilians in",
    ],
    "housing": [
        "moradia para brasileiros em",
        "quarto para brasileiros em",
        "aluguel para brasileiros em",
        "housing for brazilians in",
    ],
    "support": [
        "apoio a imigrantes em",
        "ajuda para brasileiros em",
        "recem chegados brasileiros em",
        "support for brazilians in",
    ],
    "services": [
        "servicos para brasileiros em",
        "classificados brasileiros em",
        "negocios brasileiros em",
        "services for brazilians in",
    ],
    "family": [
        "mães brasileiras em",
        "familias brasileiras em",
        "estudantes brasileiros em",
        "igreja brasileira em",
    ],
}
GOAL_GENERIC_TOKENS = {
    "buscar",
    "busca",
    "chat",
    "convite",
    "convites",
    "facebook",
    "grupo",
    "link",
    "links",
    "whatsapp",
    "zap",
    "brasil",
    "brazil",
    "eua",
    "usa",
    "estados",
    "unidos",
    "united",
    "states",
}
GOAL_TOKEN_SYNONYMS: dict[str, set[str]] = {}

# Fallbacks because Facebook's DOM changes frequently.
AD_CARD_SELECTORS = [
    '[role="article"]',
    'div[data-pagelet^="AdLibraryMobile"]',
    'div[data-pagelet^="AdLibrarySearchResult"]',
    'div.x1lliihq',
]
TEXT_SELECTORS = [
    'div[dir="auto"]',
    'span[dir="auto"]',
]
LINK_PATTERN = re.compile(
    r"(?:https?://)?chat\.whatsapp\.com/(?:invite/)?[A-Za-z0-9_-]{16,64}",
    re.IGNORECASE,
)
WHATSAPP_INVITE_CODE_PATTERN = re.compile(
    r"chat\.whatsapp\.com/(?:invite/)?([A-Za-z0-9_-]{16,64})",
    re.IGNORECASE,
)
ENCODED_WHATSAPP_PATTERN = re.compile(
    r"https?%3A%2F%2Fchat\.whatsapp\.com%2F(?:invite%2F)?[A-Za-z0-9%_-]{16,128}",
    re.IGNORECASE,
)
HREF_PATTERN = re.compile(r'href=["\\\']([^"\\\']+)["\\\']', re.IGNORECASE)
TITLE_TAG_PATTERN = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/123.0.0.0 Safari/537.36"
)
LOCATION_PROFILES = {
    "brasil": {
        "country": "BR",
        "locale": "pt-BR",
        "timezone_id": "America/Sao_Paulo",
        "geolocation": {"longitude": -46.6333, "latitude": -23.5505},
    },
    "eua": {
        "country": "US",
        "locale": "en-US",
        "timezone_id": "America/New_York",
        "geolocation": {"longitude": -74.0060, "latitude": 40.7128},
    },
}


@dataclass
class AdRecord:
    link: str
    anunciante: str
    texto_anuncio: str
    data_coleta: str
    termo_busca: str
    fonte: str


@dataclass
class AIReview:
    link: str
    ai_relevante: str
    ai_categoria: str
    ai_resumo: str


@dataclass
class QueryRow:
    job_id: str
    query_id: str
    round: int
    source: str
    city: str
    base_term: str
    expanded_query: str
    status: str
    candidates_found: int
    records_found: int


@dataclass
class CandidateRow:
    job_id: str
    query_id: str
    candidate_id: str
    source: str
    city: str
    base_term: str
    expanded_query: str
    url: str
    title: str
    snippet: str
    score_rule: float
    score_ai: float
    score_total: float
    decision: str
    reason: str
    status: str
    records_found: int


@dataclass
class InviteInspection:
    valid: bool
    identity_key: str
    group_name: str
    group_image: str
    final_url: str


@dataclass
class ValidGroupLibraryRow:
    identity_key: str
    group_name: str
    group_image: str
    invite_link: str
    final_url: str
    anunciante: str
    texto_anuncio: str
    data_coleta: str
    termo_busca: str
    fonte: str
    job_id: str
    first_seen_at: str
    last_seen_at: str


class JobStopRequested(Exception):
    pass


def build_url(term: str, country: str) -> str:
    return (
        "https://www.facebook.com/ads/library/"
        f"?active_status=all&ad_type=all&country={country}&q={quote_plus(term)}"
        "&search_type=keyword_unordered"
    )


def build_facebook_groups_url(term: str) -> str:
    return f"https://www.facebook.com/search/top/?q={quote_plus(term)}"


def build_google_dork_url(term: str) -> str:
    query = f'site:facebook.com "{term}"'
    return f"https://www.google.com/search?hl=en&num=50&q={quote_plus(query)}"


def build_bing_search_url(term: str) -> str:
    query = f'site:facebook.com "{term}"'
    return f"https://www.bing.com/search?setlang=en-US&count=50&q={quote_plus(query)}"


def build_group_search_url(group_url: str, query: str) -> str:
    base = group_url.rstrip("/")
    return f"{base}/search/?q={quote_plus(query)}"


def build_facebook_marketplace_url(term: str) -> str:
    return f"https://www.facebook.com/marketplace/search/?query={quote_plus(term)}"


def print_progress(event: str, **fields: object) -> None:
    print(json.dumps({"event": event, **fields}, ensure_ascii=False), flush=True)


def parse_bool(value: str) -> bool:
    normalized = value.strip().lower()
    if normalized in {"true", "1", "yes", "y", "sim", "s"}:
        return True
    if normalized in {"false", "0", "no", "n", "nao", "não"}:
        return False
    raise argparse.ArgumentTypeError(f"Valor booleano invalido: {value}")


async def random_delay(start: float = 0.15, end: float = 0.45) -> None:
    await asyncio.sleep(random.uniform(start, end))


def parse_region(value: str) -> str:
    normalized = value.strip().lower()
    aliases = {
        "br": "brasil",
        "brasil": "brasil",
        "brazil": "brasil",
        "us": "eua",
        "usa": "eua",
        "eua": "eua",
        "estados unidos": "eua",
        "united states": "eua",
    }
    try:
        return aliases[normalized]
    except KeyError as exc:
        raise argparse.ArgumentTypeError(
            "Regiao invalida. Use brasil ou eua."
        ) from exc


def parse_sources(value: str) -> list[str]:
    allowed = set(SUPPORTED_SOURCES)
    items = [item.strip().lower() for item in value.split(",") if item.strip()]
    if not items:
        raise argparse.ArgumentTypeError("Informe ao menos uma fonte.")
    invalid = [item for item in items if item not in allowed]
    if invalid:
        raise argparse.ArgumentTypeError(
            f"Fontes invalidas: {', '.join(invalid)}. Use: {', '.join(SUPPORTED_SOURCES)}"
        )
    unique = []
    seen = set()
    for item in items:
        if item in seen:
            continue
        seen.add(item)
        unique.append(item)
    return unique


def parse_city_strategy(value: str) -> str:
    normalized = value.strip().lower()
    allowed = {"hotspots", "capitals", "hotspots+capitals", "all"}
    if normalized not in allowed:
        raise argparse.ArgumentTypeError(
            "Estrategia de cidades invalida. Use hotspots, capitals, hotspots+capitals ou all."
        )
    return normalized


def parse_term_mode(value: str) -> str:
    normalized = value.strip().lower()
    allowed = {"ai", "city-only"}
    if normalized not in allowed:
        raise argparse.ArgumentTypeError("Modo de termos invalido. Use ai ou city-only.")
    return normalized


def apply_preset(args: argparse.Namespace) -> None:
    preset = getattr(args, "preset", "").strip().lower()
    if not preset:
        return

    if preset == "broad":
        # Baseline que mais se aproximou do fluxo vencedor da conversa:
        # discovery ampla + IA + múltiplas fontes + cobertura geográfica ampla.
        args.region = "eua"
        args.sources = ["facebook_groups"]
        args.city_strategy = "all"
        args.term_mode = "ai"
        args.ai_term_rounds = 1
        args.limit = 3
        args.terms = None
        args.terms_file = None
        if not getattr(args, "group_goal", None):
            args.group_goal = "grupos de brasileiros nos estados unidos"
        return

    raise argparse.ArgumentTypeError(f"Preset invalido: {preset}")


def ensure_job_dirs() -> None:
    JOBS_DIR.mkdir(parents=True, exist_ok=True)


def ensure_supervisor_dirs() -> None:
    SUPERVISOR_DIR.mkdir(parents=True, exist_ok=True)
    (SUPERVISOR_DIR / "reports").mkdir(parents=True, exist_ok=True)


def ensure_optimizer_dirs() -> None:
    OPTIMIZER_DIR.mkdir(parents=True, exist_ok=True)


def get_optimizer_paths() -> dict[str, Path]:
    ensure_optimizer_dirs()
    return {
        "dir": OPTIMIZER_DIR,
        "explored_groups": EXPLORED_GROUPS_FILE,
        "valid_group_library": VALID_GROUP_LIBRARY_FILE,
    }


def make_job_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"job-{stamp}-{uuid4().hex[:8]}"


def get_job_dir(job_id: str) -> Path:
    return JOBS_DIR / job_id


def get_job_paths(job_id: str) -> dict[str, Path]:
    job_dir = get_job_dir(job_id)
    return {
        "dir": job_dir,
        "job": job_dir / "job.json",
        "queries": job_dir / "queries.csv",
        "candidates": job_dir / "group_candidates.csv",
        "raw": job_dir / "raw_records.csv",
        "final": job_dir / "final_records.csv",
        "events": job_dir / "events.log",
        "run_log": job_dir / "run.log",
    }


def get_supervisor_paths() -> dict[str, Path]:
    ensure_supervisor_dirs()
    return {
        "dir": SUPERVISOR_DIR,
        "state": SUPERVISOR_DIR / "state.json",
        "backlog": SUPERVISOR_BACKLOG_FILE,
        "reports_dir": SUPERVISOR_DIR / "reports",
        "run_log": SUPERVISOR_DIR / "run.log",
    }


def append_supervisor_log(event: str, **fields: object) -> None:
    paths = get_supervisor_paths()
    payload = {"ts": utc_now_iso(), "event": event, **fields}
    with paths["run_log"].open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False) + "\n")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def save_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def valid_group_library_fieldnames() -> list[str]:
    return list(ValidGroupLibraryRow.__dataclass_fields__.keys())


def extract_facebook_group_key(url: str) -> str:
    try:
        parsed = urlparse(url)
    except Exception:
        return normalize_identity_text(url)
    parts = [part for part in parsed.path.split("/") if part]
    if "groups" in parts:
        index = parts.index("groups")
        if index + 1 < len(parts):
            return f"group:{parts[index + 1].lower()}"
    return normalize_identity_text(f"{parsed.netloc}{parsed.path}".rstrip("/"))


def normalize_facebook_group_candidate_url(url: str) -> str:
    normalized = normalize_link(url)
    parsed = urlparse(normalized)
    if "facebook.com" not in parsed.netloc.lower():
        return normalized
    parts = [part for part in parsed.path.split("/") if part]
    if "groups" in parts:
        index = parts.index("groups")
        if index + 1 < len(parts):
            group_id = parts[index + 1]
            return f"{parsed.scheme}://{parsed.netloc}/groups/{group_id}/"
    return normalized


def load_explored_groups() -> dict[str, dict]:
    path = get_optimizer_paths()["explored_groups"]
    if not path.exists():
        save_json(path, {"groups": {}})
        return {}
    payload = load_json(path)
    groups = payload.get("groups", {})
    return groups if isinstance(groups, dict) else {}


def save_explored_groups(groups: dict[str, dict]) -> None:
    save_json(get_optimizer_paths()["explored_groups"], {"groups": groups})


def get_group_cooldown_status(url: str, explored_groups: dict[str, dict], now_ts: float | None = None) -> tuple[str, float]:
    key = extract_facebook_group_key(url)
    entry = explored_groups.get(key)
    if not entry:
        return key, 0.0
    now_ts = now_ts if now_ts is not None else datetime.now(timezone.utc).timestamp()
    last_opened = float(entry.get("last_opened_ts", 0.0) or 0.0)
    last_records_found = int(entry.get("last_records_found", 0) or 0)
    cooldown = GROUP_SUCCESS_COOLDOWN_SECONDS if last_records_found > 0 else GROUP_COOLDOWN_SECONDS
    remaining = (last_opened + cooldown) - now_ts
    return key, max(0.0, remaining)


def update_explored_group(
    url: str,
    records_found: int,
    job_id: str,
    source: str,
    expanded_query: str,
    records: list[AdRecord] | None = None,
) -> None:
    groups = load_explored_groups()
    key = extract_facebook_group_key(url)
    now_iso = utc_now_iso()
    now_ts = datetime.now(timezone.utc).timestamp()
    entry = groups.get(key, {})
    previous_best = int(entry.get("last_records_found", 0) or 0)
    best_records_found = max(previous_best, int(records_found))
    cached_records: list[dict[str, str]] = list(entry.get("cached_records", [])) if isinstance(entry.get("cached_records", []), list) else []
    if records:
        cached_records = []
        seen_links: set[str] = set()
        for record in records:
            canonical_link = canonicalize_link(str(record.link))
            if not canonical_link or canonical_link.lower() in seen_links:
                continue
            if not is_group_invite_link(canonical_link):
                continue
            seen_links.add(canonical_link.lower())
            cached_records.append(
                {
                    "link": canonical_link,
                    "anunciante": str(record.anunciante or ""),
                    "texto_anuncio": str(record.texto_anuncio or ""),
                    "data_coleta": str(record.data_coleta or ""),
                    "termo_busca": str(record.termo_busca or ""),
                    "fonte": str(record.fonte or source),
                }
            )
            if len(cached_records) >= 8:
                break
    entry.update(
        {
            "group_key": key,
            "url": url,
            "last_opened_at": now_iso,
            "last_opened_ts": now_ts,
            "last_records_found": best_records_found,
            "last_records_found_current": int(records_found),
            "open_count": int(entry.get("open_count", 0) or 0) + 1,
            "job_id": job_id,
            "source": source,
            "expanded_query": expanded_query,
            "cached_records": cached_records,
        }
    )
    groups[key] = entry
    save_explored_groups(groups)


def build_reused_records_from_explored_entry(
    entry: dict,
    expanded_query: str,
    source: str,
    goal: str = "",
    limit: int = REUSED_LIBRARY_RECORD_LIMIT,
) -> list[AdRecord]:
    if goal and not text_matches_goal(expanded_query, goal):
        return []
    cached = entry.get("cached_records", [])
    if not isinstance(cached, list):
        return []
    reused: list[AdRecord] = []
    seen: set[str] = set()
    now_iso = utc_now_iso()
    entry_query = compact_whitespace(str(entry.get("expanded_query", "")))
    for item in cached:
        link = canonicalize_link(str(item.get("link", "")))
        if not link or link.lower() in seen or not is_group_invite_link(link):
            continue
        if goal and not text_matches_goal(
            " ".join(
                [
                    str(item.get("anunciante", "")),
                    str(item.get("texto_anuncio", "")),
                    str(item.get("termo_busca", "")),
                    entry_query,
                ]
            ),
            goal,
        ):
            continue
        seen.add(link.lower())
        reused.append(
            AdRecord(
                link=link,
                anunciante=compact_whitespace(str(item.get("anunciante", ""))),
                texto_anuncio=compact_whitespace(str(item.get("texto_anuncio", ""))),
                data_coleta=str(item.get("data_coleta", "")) or now_iso,
                termo_busca=f"{expanded_query} | reused_cache",
                fonte=str(item.get("fonte", "")) or source,
            )
        )
        if len(reused) >= limit:
            break
    return reused


def load_reused_records_from_library(
    expanded_query: str,
    source: str,
    goal: str = "",
    limit: int = REUSED_LIBRARY_RECORD_LIMIT,
) -> list[AdRecord]:
    if goal and not text_matches_goal(expanded_query, goal):
        return []
    query_key = normalize_search_term_key(expanded_query)
    if not query_key:
        return []
    candidates: list[tuple[str, dict]] = []
    for row in load_valid_group_library():
        row_source = normalize_identity_text(str(row.get("fonte", "")))
        if source and row_source and row_source != normalize_identity_text(source):
            continue
        row_term = compact_whitespace(str(row.get("termo_busca", "")))
        base_term = compact_whitespace(row_term.split("| group_search:")[0].split("| reused_")[0])
        row_term_key = normalize_search_term_key(base_term)
        if not row_term_key:
            continue
        if query_key not in row_term_key and row_term_key not in query_key:
            continue
        if goal and not text_matches_goal(
            " ".join(
                [
                    str(row.get("group_name", "")),
                    str(row.get("anunciante", "")),
                    str(row.get("texto_anuncio", "")),
                    row_term,
                ]
            ),
            goal,
        ):
            continue
        candidates.append((str(row.get("last_seen_at", "")), row))

    candidates.sort(key=lambda item: item[0], reverse=True)
    reused: list[AdRecord] = []
    seen: set[str] = set()
    now_iso = utc_now_iso()
    for _, row in candidates:
        link = canonicalize_link(str(row.get("invite_link", "")))
        if not link or link.lower() in seen or not is_group_invite_link(link):
            continue
        seen.add(link.lower())
        reused.append(
            AdRecord(
                link=link,
                anunciante=compact_whitespace(str(row.get("anunciante", ""))),
                texto_anuncio=compact_whitespace(str(row.get("texto_anuncio", ""))),
                data_coleta=str(row.get("data_coleta", "")) or now_iso,
                termo_busca=f"{expanded_query} | reused_library",
                fonte=str(row.get("fonte", "")) or source,
            )
        )
        if len(reused) >= limit:
            break
    return reused


def load_valid_group_library() -> list[dict[str, str]]:
    path = get_optimizer_paths()["valid_group_library"]
    if not path.exists():
        write_csv_rows(path, valid_group_library_fieldnames(), [])
        return []
    return load_csv_rows(path)


def save_valid_group_library_rows(rows: list[dict]) -> None:
    write_csv_rows(get_optimizer_paths()["valid_group_library"], valid_group_library_fieldnames(), rows)


def build_valid_group_library_lookup() -> dict[str, dict]:
    lookup: dict[str, dict] = {}
    for row in load_valid_group_library():
        identity_key = compact_whitespace(str(row.get("identity_key", ""))).lower()
        if identity_key:
            lookup[identity_key] = row
        invite_link = canonicalize_link(str(row.get("invite_link", "")))
        if invite_link:
            lookup[invite_link.lower()] = row
        final_url = canonicalize_link(str(row.get("final_url", "")))
        if final_url:
            lookup[final_url.lower()] = row
    return lookup


def saved_group_fieldnames() -> list[str]:
    return [
        "group_name",
        "group_image",
        "link",
        "termo_busca",
        "fonte",
        "job_id",
        "first_seen_at",
        "last_seen_at",
    ]


def load_saved_group_rows() -> list[dict[str, str]]:
    by_link: dict[str, dict[str, str]] = {}
    for row in load_valid_group_library():
        link = extract_canonical_group_invite_link(str(row.get("final_url", "") or row.get("invite_link", "")))
        if not link:
            continue
        group_name = compact_whitespace(str(row.get("group_name", "")))
        if is_generic_invite_title(group_name):
            group_name = ""
        group_image = str(row.get("group_image", "")).strip()
        if is_default_whatsapp_group_image(group_image):
            group_image = ""
        if not group_name and not group_image:
            continue
        payload = {
            "group_name": group_name,
            "group_image": group_image,
            "link": link,
            "termo_busca": str(row.get("termo_busca", "")),
            "fonte": str(row.get("fonte", "")),
            "job_id": str(row.get("job_id", "")),
            "first_seen_at": str(row.get("first_seen_at", "")),
            "last_seen_at": str(row.get("last_seen_at", "")),
        }
        key = link.lower()
        existing = by_link.get(key)
        if not existing:
            by_link[key] = payload
            continue
        current_quality = int(bool(existing.get("group_name"))) + int(bool(existing.get("group_image")))
        next_quality = int(bool(group_name)) + int(bool(group_image))
        if (next_quality, payload.get("last_seen_at", "")) >= (current_quality, existing.get("last_seen_at", "")):
            by_link[key] = payload
    return sorted(
        by_link.values(),
        key=lambda item: (item.get("last_seen_at", ""), item.get("group_name", "")),
        reverse=True,
    )


def serialize_saved_groups_csv(rows: list[dict[str, str]]) -> str:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=saved_group_fieldnames())
    writer.writeheader()
    for row in rows:
        writer.writerow({field: row.get(field, "") for field in saved_group_fieldnames()})
    return output.getvalue()


def hydrate_preview_rows_from_library(rows: list[dict], lookup: dict[str, dict]) -> list[dict]:
    for row in rows:
        identity_key = compact_whitespace(str(row.get("identity_key", ""))).lower()
        canonical_link = canonicalize_link(str(row.get("link", ""))).lower()
        match = lookup.get(identity_key) or lookup.get(canonical_link)
        if not match:
            continue
        library_name = str(match.get("group_name", ""))
        library_image = str(match.get("group_image", ""))
        if is_generic_invite_title(library_name):
            library_name = ""
        if is_default_whatsapp_group_image(library_image):
            library_image = ""
        if not library_name and not library_image:
            continue
        row["valid"] = row.get("valid", "") or "true"
        row["group_name"] = row.get("group_name", "") or library_name
        row["group_image"] = row.get("group_image", "") or library_image
        row["final_url"] = row.get("final_url", "") or str(match.get("final_url", ""))
        row["identity_key"] = row.get("identity_key", "") or str(match.get("identity_key", ""))
    return rows


def update_valid_group_library(job_id: str, final_rows: list[dict]) -> int:
    existing_rows = load_valid_group_library()
    by_identity: dict[str, dict] = {}
    for row in existing_rows:
        identity = compact_whitespace(str(row.get("identity_key", ""))).lower()
        if identity:
            by_identity[identity] = row
    updated = 0
    now_iso = utc_now_iso()
    for row in final_rows:
        if str(row.get("valid", "")).lower() != "true":
            continue
        identity = compact_whitespace(str(row.get("identity_key", ""))).lower()
        if not identity:
            continue
        current = by_identity.get(identity)
        payload = ValidGroupLibraryRow(
            identity_key=identity,
            group_name=compact_whitespace(str(row.get("group_name", ""))),
            group_image=str(row.get("group_image", "")),
            invite_link=str(row.get("link", "")),
            final_url=str(row.get("final_url", "")),
            anunciante=str(row.get("anunciante", "")),
            texto_anuncio=str(row.get("texto_anuncio", "")),
            data_coleta=str(row.get("data_coleta", "")),
            termo_busca=str(row.get("termo_busca", "")),
            fonte=str(row.get("fonte", "")),
            job_id=job_id,
            first_seen_at=str(current.get("first_seen_at", "")) if current else now_iso,
            last_seen_at=now_iso,
        )
        by_identity[identity] = asdict(payload)
        updated += 1
    if updated:
        save_valid_group_library_rows(list(by_identity.values()))
    return updated


def rebuild_optimizer_state_from_jobs() -> dict[str, int]:
    explored_groups: dict[str, dict] = {}
    library_rows: list[dict] = []
    for job_id in list_job_ids():
        paths = get_job_paths(job_id)
        if paths["candidates"].exists():
            for row in load_csv_rows(paths["candidates"]):
                url = str(row.get("url", ""))
                if not url:
                    continue
                status = str(row.get("status", ""))
                if status not in {"completed", "ranked"}:
                    continue
                key = extract_facebook_group_key(url)
                last_records_found = int(row.get("records_found", "0") or 0)
                entry = explored_groups.get(key, {})
                entry.update(
                    {
                        "group_key": key,
                        "url": url,
                        "last_opened_at": utc_now_iso(),
                        "last_opened_ts": datetime.now(timezone.utc).timestamp(),
                        "last_records_found": max(last_records_found, int(entry.get("last_records_found", 0) or 0)),
                        "open_count": int(entry.get("open_count", 0) or 0) + 1,
                        "job_id": job_id,
                        "source": str(row.get("source", "")),
                        "expanded_query": str(row.get("expanded_query", "")),
                    }
                )
                explored_groups[key] = entry
        if paths["final"].exists():
            library_rows.extend(load_csv_rows(paths["final"]))
    save_explored_groups(explored_groups)
    update_valid_group_library("historical-rebuild", library_rows)
    return {
        "explored_groups": len(explored_groups),
        "library_rows_seen": len(library_rows),
        "library_rows_saved": len(load_valid_group_library()),
    }


def default_supervisor_state() -> dict:
    return {
        "status": "idle",
        "created_at": utc_now_iso(),
        "started_at": "",
        "stopped_at": "",
        "last_cycle_at": "",
        "current_cycle_id": "",
        "cycle_count": 0,
        "run_pid": 0,
        "stop_requested": False,
        "interval_seconds": DEFAULT_SUPERVISOR_INTERVAL,
        "max_running_jobs": DEFAULT_SUPERVISOR_MAX_RUNNING_JOBS,
        "active_job_id": "",
        "last_report_path": "",
        "last_error": "",
        "last_diagnosis_signature": "",
        "last_diagnosis_repeat_count": 0,
        "last_diagnosis_job_id": "",
    }


def load_supervisor_state() -> dict:
    path = get_supervisor_paths()["state"]
    if not path.exists():
        state = default_supervisor_state()
        save_json(path, state)
        return state
    state = load_json(path)
    merged = default_supervisor_state()
    merged.update(state)
    return merged


def save_supervisor_state(state: dict) -> None:
    save_json(get_supervisor_paths()["state"], state)


def load_supervisor_backlog() -> list[dict]:
    path = get_supervisor_paths()["backlog"]
    if not path.exists():
        save_json(path, {"items": []})
        return []
    payload = load_json(path)
    items = payload.get("items", [])
    return items if isinstance(items, list) else []


def save_supervisor_backlog(items: list[dict]) -> None:
    save_json(get_supervisor_paths()["backlog"], {"items": items})


def load_csv_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def write_csv_rows(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def append_csv_rows(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    if not rows:
        return
    file_exists = path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        if not file_exists:
            writer.writeheader()
        for row in rows:
            writer.writerow(row)


def read_tail_lines(path: Path, max_lines: int = 80) -> str:
    if not path.exists():
        return ""
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception:
        return ""
    return "\n".join(lines[-max_lines:])


def save_supervisor_report(cycle_id: str, payload: dict) -> Path:
    path = get_supervisor_paths()["reports_dir"] / f"{cycle_id}.json"
    save_json(path, payload)
    return path


def list_supervisor_reports(limit: int = 20) -> list[dict]:
    reports_dir = get_supervisor_paths()["reports_dir"]
    reports: list[dict] = []
    for path in sorted(reports_dir.glob("*.json"), reverse=True)[:limit]:
        try:
            payload = load_json(path)
            payload["_path"] = str(path)
            reports.append(payload)
        except Exception:
            continue
    return reports


def build_supervisor_diagnosis_signature(
    running_health: list[dict],
    diagnostics_pool: list[dict],
    replaced_jobs: list[str],
) -> str:
    signature_parts: list[str] = []
    for item in sorted(running_health, key=lambda row: str(row.get("job_id", ""))):
        job_id = str(item.get("job_id", ""))
        if not job_id:
            continue
        parts = [
            job_id,
            "blocked" if item.get("blocked") else "healthy",
            "low" if item.get("low_yield") else "ok",
            str(int(item.get("completed_queries", 0) or 0)),
            str(round(float(item.get("zero_result_ratio", 0.0) or 0.0), 3)),
            str(int(item.get("raw_unique_total", 0) or 0)),
        ]
        signature_parts.append("|".join(parts))
    for diagnostics in diagnostics_pool[:2]:
        job_id = str(diagnostics.get("job_id", ""))
        for stat in diagnostics.get("source_stats", []):
            source = str(stat.get("source", ""))
            if not source:
                continue
            signature_parts.append(
                f"{job_id}:{source}:{int(stat.get('completed', 0) or 0)}:{int(stat.get('records_total', 0) or 0)}:{float(stat.get('zero_ratio', 0.0) or 0.0):.3f}"
            )
        for signal in diagnostics.get("signals", [])[:4]:
            signature_parts.append(f"{job_id}:signal:{signal}")
    for job_id in sorted(replaced_jobs):
        signature_parts.append(f"replaced:{job_id}")
    return "||".join(signature_parts)


def count_repeated_supervisor_signature(recent_reports: list[dict], signature: str) -> int:
    if not signature:
        return 0
    count = 0
    for report in recent_reports:
        if str(report.get("diagnosis_signature", "")) == signature:
            count += 1
        else:
            break
    return count


def append_job_event(job_id: str, event: str, **fields: object) -> None:
    paths = get_job_paths(job_id)
    payload = {"ts": utc_now_iso(), "event": event, **fields}
    with paths["events"].open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False) + "\n")


def strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text or "")
    return "".join(char for char in normalized if not unicodedata.combining(char))


def normalize_search_term_key(value: str) -> str:
    normalized = strip_accents(compact_whitespace(value)).lower()
    normalized = re.sub(r"[^\w\s]", " ", normalized)
    tokens: list[str] = []
    for token in normalized.split():
        token = SEARCH_TERM_EQUIVALENTS.get(token, token)
        if token in SEARCH_TERM_STOPWORDS:
            continue
        tokens.append(token)
    normalized = compact_whitespace(" ".join(tokens))
    return normalized or compact_whitespace(strip_accents(value)).lower()


def normalize_goal_token(token: str) -> str:
    normalized = strip_accents(token or "").lower()
    normalized = re.sub(r"[^\w]", "", normalized)
    if normalized.endswith("coes") and len(normalized) > 6:
        normalized = f"{normalized[:-4]}cao"
    elif normalized.endswith("oes") and len(normalized) > 6:
        normalized = f"{normalized[:-3]}ao"
    elif normalized.endswith("es") and len(normalized) > 5:
        normalized = normalized[:-2]
    elif normalized.endswith("s") and len(normalized) > 4:
        normalized = normalized[:-1]
    return normalized


def extract_goal_specific_tokens(value: str) -> set[str]:
    tokens: set[str] = set()
    for raw_token in normalize_search_term_key(value).split():
        token = normalize_goal_token(raw_token)
        if len(token) < 3 or token in GOAL_GENERIC_TOKENS:
            continue
        tokens.add(token)
    expanded = set(tokens)
    for token in list(tokens):
        expanded.update(GOAL_TOKEN_SYNONYMS.get(token, set()))
    return expanded


def goal_topic_phrase(goal: str) -> str:
    topic_tokens: list[str] = []
    for raw_token in normalize_search_term_key(goal).split():
        token = normalize_goal_token(raw_token)
        if len(token) < 3 or token in GOAL_GENERIC_TOKENS:
            continue
        topic_tokens.append(raw_token)
    return compact_whitespace(" ".join(topic_tokens))


def text_matches_goal(value: str, goal: str) -> bool:
    goal_tokens = extract_goal_specific_tokens(goal)
    if not goal_tokens:
        return True
    value_tokens = extract_goal_specific_tokens(value)
    return bool(goal_tokens & value_tokens)


def term_matches_goal(term: str, goal: str, allow_generic: bool = False) -> bool:
    goal_tokens = extract_goal_specific_tokens(goal)
    if not goal_tokens:
        return True
    if text_matches_goal(term, goal):
        return True
    return bool(allow_generic and is_generic_base_term(term))


def score_term_goal_alignment(term: str, goal: str) -> float:
    goal_tokens = extract_goal_specific_tokens(goal)
    if not goal_tokens:
        return 0.0
    term_tokens = extract_goal_specific_tokens(term)
    return float(len(goal_tokens & term_tokens))


def detect_term_clusters(value: str) -> set[str]:
    normalized = normalize_search_term_key(value)
    clusters: set[str] = set()
    if any(token in normalized for token in ["community", "comunidade", "grupo", "brasileiro", "brazilian", "networking"]):
        clusters.add("community")
    if any(token in normalized for token in ["emprego", "trabalho", "jobs", "hiring", "oportunidades"]):
        clusters.add("jobs")
    if any(token in normalized for token in ["moradia", "quarto", "aluguel", "rent", "housing", "roommate"]):
        clusters.add("housing")
    if any(token in normalized for token in ["apoio", "support", "ajuda", "imigrantes", "recem", "documentos", "vistos"]):
        clusters.add("support")
    if any(token in normalized for token in ["servicos", "services", "classificados", "negocios", "tax", "cleaning", "construction"]):
        clusters.add("services")
    if any(token in normalized for token in ["mae", "familias", "estudantes", "igreja", "school"]):
        clusters.add("family")
    return clusters


def is_generic_base_term(value: str) -> bool:
    normalized = normalize_search_term_key(value)
    return normalized in {
        "grupo whatsapp",
        "grupo de whatsapp",
        "whatsapp group",
        "link grupo whatsapp",
        "entre grupo whatsapp",
    }


def detect_known_cities(value: str, limit: int = 4) -> list[str]:
    normalized = normalize_search_term_key(value)
    matches: list[str] = []
    for city in sorted(ALL_TARGET_CITIES, key=len, reverse=True):
        city_key = normalize_search_term_key(city)
        if not city_key or city_key not in normalized:
            continue
        if city in matches:
            continue
        matches.append(city)
        if len(matches) >= limit:
            break
    return matches


def detect_known_regions(value: str, limit: int = 6) -> list[str]:
    normalized = normalize_search_term_key(value)
    matches: list[str] = []
    for region in sorted(ALL_TARGET_REGIONS, key=len, reverse=True):
        region_key = normalize_search_term_key(region)
        if not region_key or region_key not in normalized:
            continue
        if region in matches:
            continue
        matches.append(region)
        if len(matches) >= limit:
            break
    return matches


def is_location_like_goal(goal: str) -> bool:
    goal_clean = compact_whitespace(goal)
    if not goal_clean:
        return False
    goal_key = normalize_search_term_key(goal_clean)
    location_keys = {
        normalize_search_term_key(item)
        for item in detect_known_cities(goal_clean, limit=8) + detect_known_regions(goal_clean, limit=12)
    }
    if not location_keys:
        return False
    non_location_tokens = [
        token
        for token in normalize_search_term_key(goal_clean).split()
        if token and token not in location_keys
    ]
    return goal_key in location_keys or len(non_location_tokens) <= 1


def is_literal_phrase_goal(goal: str) -> bool:
    goal_clean = compact_whitespace(goal)
    if not goal_clean:
        return False
    normalized_tokens = normalize_search_term_key(goal_clean).split()
    if not normalized_tokens or len(normalized_tokens) > 4:
        return False
    meaningful_tokens = [token for token in normalized_tokens if token not in GOAL_GENERIC_TOKENS]
    if not meaningful_tokens:
        return False
    if detect_term_clusters(goal_clean):
        return False
    return True


def expand_base_terms_by_clusters(labels: list[str], limit: int = 8) -> list[str]:
    expanded: list[str] = []
    seen: set[str] = set()
    clusters: list[str] = []
    for label in labels:
        for cluster in detect_term_clusters(label):
            if cluster not in clusters:
                clusters.append(cluster)
    for cluster in clusters:
        for term in CLUSTER_BASE_TERM_VARIANTS.get(cluster, []):
            key = normalize_search_term_key(term)
            if not key or key in seen:
                continue
            seen.add(key)
            expanded.append(term)
            if len(expanded) >= limit:
                return expanded
    return expanded


def build_query_identity(source: str, expanded_query: str) -> str:
    return f"{normalize_identity_text(source)}::{normalize_search_term_key(expanded_query)}"


def should_skip_repeated_query(expanded_query: str, learning: dict, relaxed: bool = False) -> bool:
    expanded_key = normalize_search_term_key(expanded_query)
    expanded = learning.get("expanded_query_stats", {}).get(expanded_key, {})
    explored = learning.get("explored_query_stats", {}).get(expanded_key, {})
    completed = float(expanded.get("completed", 0.0) or 0.0)
    candidates = float(expanded.get("candidates", 0.0) or 0.0)
    records = float(expanded.get("records", 0.0) or 0.0)
    zero = float(expanded.get("zero", 0.0) or 0.0)
    cooldown_only = float(expanded.get("cooldown_only", 0.0) or 0.0)
    opens = float(explored.get("opens", 0.0) or 0.0)
    hits = float(explored.get("hits", 0.0) or 0.0)
    zero_ratio = (zero / completed) if completed else 0.0
    if relaxed:
        return bool(
            (cooldown_only >= 6)
            or (completed >= 3 and records > 0)
            or (opens >= 40 and (hits / max(opens, 1.0)) <= 0.08)
            or (opens >= 80 and hits <= 2)
        )
    return bool(
        (cooldown_only >= 6)
        or (completed >= 3 and records > 0)
        or (completed >= 12 and records == 0 and candidates == 0)
        or
        (completed >= 16 and records > 0)
        or (completed >= 30)
        or
        (completed >= 8 and records == 0)
        or (completed >= 12 and records <= 1 and zero_ratio >= 0.85)
        or (opens >= 12 and hits == 0)
        or (opens >= 24 and hits <= 1)
        or (opens >= 40 and (hits / max(opens, 1.0)) <= 0.08)
    )


def build_query_text(city: str, base_term: str) -> str:
    city = compact_whitespace(city)
    base_term = compact_whitespace(base_term)
    if not city:
        return base_term
    if not base_term:
        return city
    base_key = normalize_search_term_key(base_term)
    city_key = normalize_search_term_key(city)
    if city_key and city_key in base_key:
        return base_term
    if re.search(r"\b(em|in|near|around)$", base_term, flags=re.IGNORECASE):
        return compact_whitespace(f"{base_term} {city}")
    if re.search(r"\bna regiao$|\bna região$|\bda regiao$|\bda região$", base_term, flags=re.IGNORECASE):
        return compact_whitespace(f"{base_term} de {city}")
    return compact_whitespace(f"{base_term} {city}")


def build_default_base_terms(region: str) -> list[str]:
    return DEFAULT_BASE_TERMS.get(region, DEFAULT_BASE_TERMS["brasil"])[:]


def build_goal_base_terms(goal: str, region: str, limit: int = 12) -> list[str]:
    goal_clean = compact_whitespace(goal)
    topic = goal_topic_phrase(goal_clean)
    literal_goal = is_location_like_goal(goal_clean) or is_literal_phrase_goal(goal_clean)
    terms: list[str] = []
    seen: set[str] = set()

    def add(term: str) -> None:
        term = compact_whitespace(term)
        key = normalize_search_term_key(term)
        if not term or not key or key in seen:
            return
        seen.add(key)
        terms.append(term)

    if goal_clean:
        add(goal_clean)
    if literal_goal and goal_clean:
        add(f"grupo {goal_clean}")
        add(f"grupos {goal_clean}")
        add(f"group {goal_clean}")
        add(f"groups {goal_clean}")
        add(f"facebook groups {goal_clean}")
        add(f"whatsapp {goal_clean}")
        add(f"chat whatsapp {goal_clean}")
        add(f"community {goal_clean}")
        add(f"{goal_clean} community")
        return terms[:limit]
    if topic:
        add(f"grupo de {topic}")
        add(f"grupos de {topic}")
        add(f"{topic} whatsapp")
        add(f"grupo whatsapp {topic}")
        add(f"comunidade {topic}")
        add(f"link grupo {topic}")
        add(f"group {topic}")
        add(f"groups {topic}")
        add(f"facebook groups {topic}")
        add(f"community {topic}")
        add(f"{topic} community")
        add(f"chat whatsapp {topic}")

    if not terms:
        for term in build_default_base_terms(region):
            add(term)
    return terms[:limit]


def ensure_recall_anchor_terms(
    base_terms: list[str],
    region: str,
    minimum: int = MIN_RECALL_ANCHOR_TERMS,
    goal: str = "",
) -> list[str]:
    anchors = RECALL_ANCHOR_TERMS.get(region, RECALL_ANCHOR_TERMS.get("brasil", []))
    out: list[str] = []
    seen: set[str] = set()
    anchor_count = 0
    anchor_keys = {normalize_search_term_key(item) for item in anchors}
    for term in base_terms:
        key = normalize_search_term_key(term)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(compact_whitespace(term))
        if key in anchor_keys:
            anchor_count += 1
    if extract_goal_specific_tokens(goal):
        return out
    if anchor_count >= minimum:
        return out
    for anchor in anchors:
        key = normalize_search_term_key(anchor)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(anchor)
        anchor_count += 1
        if anchor_count >= minimum:
            break
    return out


def strip_known_cities_from_text(value: str) -> str:
    cleaned = compact_whitespace(value)
    if not cleaned:
        return ""
    for city in sorted(set(US_HOTSPOT_CITIES + US_STATE_CAPITALS + US_COMMON_CITIES), key=len, reverse=True):
        cleaned = re.sub(rf"\b{re.escape(city)}\b", " ", cleaned, flags=re.IGNORECASE)
    return compact_whitespace(cleaned)


def infer_base_terms_from_labels(labels: list[str], region: str, limit: int = 8) -> list[str]:
    seeds: list[str] = []
    seen: set[str] = set()
    for label in labels:
        cleaned = strip_known_cities_from_text(label)
        cleaned = re.sub(r"\b(whatsapp|grupo|community|community group)\b\s*$", "", cleaned, flags=re.IGNORECASE)
        cleaned = compact_whitespace(cleaned)
        if len(cleaned) < 6:
            continue
        key = normalize_identity_text(cleaned)
        if key in seen:
            continue
        seen.add(key)
        seeds.append(cleaned)
        if len(seeds) >= limit:
            break
    for default_term in build_default_base_terms(region):
        key = normalize_identity_text(default_term)
        if key in seen:
            continue
        seen.add(key)
        seeds.append(default_term)
        if len(seeds) >= limit:
            break
    return seeds


def collect_historical_query_learning(max_jobs: int = 120) -> dict:
    term_stats: dict[str, dict[str, float]] = {}
    city_stats: dict[str, dict[str, float]] = {}
    city_term_stats: dict[tuple[str, str], dict[str, float]] = {}
    expanded_query_stats: dict[str, dict[str, float]] = {}
    query_attempt_stats: dict[tuple[str, str], dict[str, float]] = {}
    for job_id in list_job_ids()[:max(1, max_jobs)]:
        candidate_path = get_job_paths(job_id)["candidates"]
        if candidate_path.exists():
            for row in load_csv_rows(candidate_path):
                query_id = str(row.get("query_id", ""))
                if not query_id:
                    continue
                stats = query_attempt_stats.setdefault(
                    (job_id, query_id),
                    {"total": 0.0, "opened": 0.0, "cooldown_only": 0.0, "reserved": 0.0},
                )
                stats["total"] += 1.0
                decision = str(row.get("decision", ""))
                status = str(row.get("status", ""))
                if decision == "open" or status == "completed":
                    stats["opened"] += 1.0
                if decision == "skip_recently_explored":
                    stats["cooldown_only"] += 1.0
                if decision == "skip_reserved":
                    stats["reserved"] += 1.0
        path = get_job_paths(job_id)["queries"]
        if not path.exists():
            continue
        for row in load_csv_rows(path):
            city = compact_whitespace(str(row.get("city", "")))
            term = compact_whitespace(str(row.get("base_term", "")))
            expanded_query = compact_whitespace(str(row.get("expanded_query", "")))
            city_key = normalize_search_term_key(city)
            term_key = normalize_search_term_key(term)
            expanded_query_key = normalize_search_term_key(expanded_query)
            status = str(row.get("status", ""))
            completed = 1 if status == "completed" else 0
            candidates = int(row.get("candidates_found", "0") or 0)
            records = int(row.get("records_found", "0") or 0)
            query_id = str(row.get("query_id", ""))
            attempt_stats = query_attempt_stats.get((job_id, query_id), {})
            total_candidates = float(attempt_stats.get("total", 0.0) or 0.0)
            opened_candidates = float(attempt_stats.get("opened", 0.0) or 0.0)
            cooldown_skips = float(attempt_stats.get("cooldown_only", 0.0) or 0.0)
            reserved_skips = float(attempt_stats.get("reserved", 0.0) or 0.0)
            cooldown_only = bool(total_candidates > 0 and opened_candidates == 0 and (cooldown_skips + reserved_skips) >= total_candidates)
            effective_completed = 0 if cooldown_only else completed
            zero = 1 if effective_completed and records == 0 else 0

            if term_key:
                stats = term_stats.setdefault(term_key, {"completed": 0.0, "candidates": 0.0, "records": 0.0, "zero": 0.0})
                stats["completed"] += effective_completed
                stats["candidates"] += candidates
                stats["records"] += records
                stats["zero"] += zero
            if city_key:
                stats = city_stats.setdefault(city_key, {"completed": 0.0, "candidates": 0.0, "records": 0.0, "zero": 0.0})
                stats["completed"] += effective_completed
                stats["candidates"] += candidates
                stats["records"] += records
                stats["zero"] += zero
            if city_key and term_key:
                stats = city_term_stats.setdefault((city_key, term_key), {"completed": 0.0, "candidates": 0.0, "records": 0.0, "zero": 0.0})
                stats["completed"] += effective_completed
                stats["candidates"] += candidates
                stats["records"] += records
                stats["zero"] += zero
            if expanded_query_key:
                stats = expanded_query_stats.setdefault(expanded_query_key, {"completed": 0.0, "candidates": 0.0, "records": 0.0, "zero": 0.0, "cooldown_only": 0.0})
                stats["completed"] += effective_completed
                stats["candidates"] += candidates
                stats["records"] += records
                stats["zero"] += zero
                stats["cooldown_only"] += 1.0 if cooldown_only else 0.0
    explored_groups = load_explored_groups()
    explored_query_stats: dict[str, dict[str, float]] = {}
    for entry in explored_groups.values():
        expanded_query = compact_whitespace(str(entry.get("expanded_query", "")))
        expanded_query_key = normalize_search_term_key(expanded_query)
        if not expanded_query_key:
            continue
        stats = explored_query_stats.setdefault(expanded_query_key, {"opens": 0.0, "hits": 0.0})
        stats["opens"] += float(entry.get("open_count", 0) or 0)
        if int(entry.get("last_records_found", 0) or 0) > 0:
            stats["hits"] += 1.0
    return {
        "term_stats": term_stats,
        "city_stats": city_stats,
        "city_term_stats": city_term_stats,
        "expanded_query_stats": expanded_query_stats,
        "explored_query_stats": explored_query_stats,
    }


def choose_base_terms_for_city(
    city: str,
    base_terms: list[str],
    learning: dict,
    limit: int | None = None,
    goal: str = "",
) -> list[str]:
    term_stats = learning.get("term_stats", {})
    city_stats = learning.get("city_stats", {})
    city_term_stats = learning.get("city_term_stats", {})
    expanded_query_stats = learning.get("expanded_query_stats", {})
    explored_query_stats = learning.get("explored_query_stats", {})
    city_key = normalize_search_term_key(city)
    has_goal_tokens = bool(extract_goal_specific_tokens(goal))

    city_completed = float(city_stats.get(city_key, {}).get("completed", 0.0) or 0.0)
    city_records = float(city_stats.get(city_key, {}).get("records", 0.0) or 0.0)
    if limit is None:
        if city_records >= 10:
            limit = 5
        elif city_records >= 1:
            limit = 4
        elif city_completed >= 8:
            limit = 2
        else:
            limit = 3

    scored: list[tuple[float, str]] = []
    goal_key = normalize_search_term_key(goal)
    for term_index, base_term in enumerate(base_terms):
        expanded_query = build_query_text(city, base_term)
        term_key = normalize_search_term_key(base_term)
        expanded_query_key = normalize_search_term_key(expanded_query)
        term_completed = float(term_stats.get(term_key, {}).get("completed", 0.0) or 0.0)
        term_records = float(term_stats.get(term_key, {}).get("records", 0.0) or 0.0)
        term_zero = float(term_stats.get(term_key, {}).get("zero", 0.0) or 0.0)
        pair = city_term_stats.get((city_key, term_key), {})
        pair_completed = float(pair.get("completed", 0.0) or 0.0)
        pair_records = float(pair.get("records", 0.0) or 0.0)
        pair_zero = float(pair.get("zero", 0.0) or 0.0)
        pair_candidates = float(pair.get("candidates", 0.0) or 0.0)
        expanded = expanded_query_stats.get(expanded_query_key, {})
        expanded_completed = float(expanded.get("completed", 0.0) or 0.0)
        expanded_records = float(expanded.get("records", 0.0) or 0.0)
        explored = explored_query_stats.get(expanded_query_key, {})
        explored_opens = float(explored.get("opens", 0.0) or 0.0)
        explored_hits = float(explored.get("hits", 0.0) or 0.0)

        score = 0.0
        score += pair_records * 8.0
        score += pair_candidates * 0.35
        score += term_records * 1.8
        score += expanded_records * 1.0
        if pair_completed >= 2 and pair_records == 0:
            score -= 12.0
        if term_completed >= 8 and term_records == 0:
            score -= 8.0
        if expanded_completed >= 4 and expanded_records == 0:
            score -= 15.0
        if term_zero >= 10:
            score -= 4.0
        score -= explored_opens * 0.8
        score += explored_hits * 6.0
        if pair_completed >= 3 and pair_records == 0:
            score -= 25.0
        if term_completed >= 12 and term_records == 0:
            score -= 22.0
        if expanded_completed >= 6 and expanded_records <= 1:
            score -= 28.0
        if expanded_completed >= 12 and expanded_records > 0:
            score -= 20.0
        if expanded_completed >= 20:
            score -= 35.0
        if explored_opens >= 8 and explored_hits == 0:
            score -= 35.0
        if explored_opens >= 18 and explored_hits <= 1:
            score -= 55.0
        if explored_opens >= 40 and (explored_hits / max(explored_opens, 1.0)) <= 0.08:
            score -= 75.0
        if is_generic_base_term(base_term):
            score -= 20.0
            if term_completed >= 3:
                score -= 30.0
        if not has_goal_tokens and any(token in normalize_identity_text(base_term) for token in ["grupo de brasileiros", "comunidade brasileira", "brazilian community"]):
            score += 1.5
        if not has_goal_tokens and any(token in normalize_identity_text(base_term) for token in ["servicos", "services", "apoio", "support", "moradia", "quarto", "emprego", "jobs"]):
            score += 4.0
        if has_goal_tokens:
            if goal_key and term_key == goal_key:
                score += 60.0
            score -= term_index * 0.05
        scored.append((score, base_term))

    scored.sort(key=lambda item: (-item[0], item[1]))
    selected: list[str] = []
    seen: set[str] = set()
    for _, base_term in scored:
        key = normalize_identity_text(base_term)
        if key in seen:
            continue
        seen.add(key)
        selected.append(base_term)
        if len(selected) >= limit:
            break

    if not selected:
        selected = base_terms[:limit]
    return selected


def collect_historical_positive_base_terms(limit: int = 8, max_jobs: int = 80) -> list[str]:
    scored: dict[str, dict[str, float | str]] = {}
    recent_jobs = list_job_ids()[:max(1, max_jobs)]
    scanned_rows = 0
    for job_id in recent_jobs:
        query_path = get_job_paths(job_id)["queries"]
        if not query_path.exists():
            continue
        for row in load_csv_rows(query_path):
            scanned_rows += 1
            status = str(row.get("status", ""))
            if status != "completed":
                continue
            records_found = int(row.get("records_found", "0") or 0)
            if records_found <= 0:
                continue
            base_term = compact_whitespace(str(row.get("base_term", "")))
            term_key = normalize_search_term_key(base_term)
            if not term_key:
                continue
            entry = scored.setdefault(
                term_key,
                {"term": base_term or term_key, "records": 0.0, "hits": 0.0},
            )
            if base_term and len(base_term) > len(str(entry.get("term", ""))):
                entry["term"] = base_term
            entry["records"] = float(entry.get("records", 0.0) or 0.0) + float(records_found)
            entry["hits"] = float(entry.get("hits", 0.0) or 0.0) + 1.0
        if scanned_rows >= 8000 and len(scored) >= limit * 3:
            break

    ranked = sorted(
        scored.values(),
        key=lambda item: (-float(item.get("records", 0.0) or 0.0), -float(item.get("hits", 0.0) or 0.0), str(item.get("term", ""))),
    )
    terms: list[str] = []
    seen: set[str] = set()
    for item in ranked:
        term = compact_whitespace(str(item.get("term", "")))
        key = normalize_search_term_key(term)
        if not term or not key or key in seen:
            continue
        seen.add(key)
        terms.append(term)
        if len(terms) >= limit:
            break
    return terms


def choose_adaptive_city_list(
    region: str,
    city_strategy: str,
    learning: dict,
    limit: int = 8,
) -> list[str]:
    seed_cities = get_city_seed_list(region, city_strategy)
    if not seed_cities:
        return [""]

    city_stats = learning.get("city_stats", {})
    explored_query_stats = learning.get("explored_query_stats", {})
    saved_rows = load_saved_group_rows()
    saved_city_hits: dict[str, int] = {}
    seed_keys = {normalize_search_term_key(city): city for city in seed_cities}

    for row in saved_rows:
        haystack = normalize_search_term_key(str(row.get("termo_busca", "")))
        for city_key, city in seed_keys.items():
            if city_key and city_key in haystack:
                saved_city_hits[city] = saved_city_hits.get(city, 0) + 1
                break

    ranked: list[tuple[float, str, float, float]] = []
    for index, city in enumerate(seed_cities):
        city_key = normalize_search_term_key(city)
        stats = city_stats.get(city_key, {})
        completed = float(stats.get("completed", 0.0) or 0.0)
        candidates = float(stats.get("candidates", 0.0) or 0.0)
        records = float(stats.get("records", 0.0) or 0.0)
        zero = float(stats.get("zero", 0.0) or 0.0)
        explored_opens = sum(
            float(value.get("opens", 0.0) or 0.0)
            for query, value in explored_query_stats.items()
            if city_key and city_key in normalize_search_term_key(query)
        )
        explored_hits = sum(
            float(value.get("hits", 0.0) or 0.0)
            for query, value in explored_query_stats.items()
            if city_key and city_key in normalize_search_term_key(query)
        )
        score = 0.0
        score += records * 14.0
        score += saved_city_hits.get(city, 0) * 10.0
        score += candidates * 0.18
        score += explored_hits * 5.0
        score -= zero * 0.7
        score -= min(explored_opens, 80.0) * 0.45
        if completed == 0:
            score += 6.0
        if completed >= 8 and records == 0:
            score -= 22.0
        if explored_opens >= 24 and explored_hits <= 1:
            score -= 24.0
        score -= index * 0.01
        ranked.append((score, city, records, completed))

    ranked.sort(key=lambda item: (-item[0], item[1]))
    winners = [city for _, city, records, _ in ranked if records > 0 or saved_city_hits.get(city, 0) > 0]
    explorers = [
        city
        for _, city, records, completed in ranked
        if records <= 0 and saved_city_hits.get(city, 0) == 0 and completed <= 3
    ]
    fallback = [city for _, city, _, _ in ranked]

    selected: list[str] = []
    seen: set[str] = set()

    def add_city(city: str) -> None:
        key = normalize_search_term_key(city)
        if not key or key in seen:
            return
        seen.add(key)
        selected.append(city)

    target = max(1, limit)
    while len(selected) < target and (winners or explorers):
        for _ in range(2):
            if winners and len(selected) < target:
                add_city(winners.pop(0))
        if explorers and len(selected) < target:
            add_city(explorers.pop(0))

    for city in fallback:
        if len(selected) >= target:
            break
        add_city(city)
    return selected[:target]


def list_job_ids() -> list[str]:
    ensure_job_dirs()
    job_ids = [path.name for path in JOBS_DIR.iterdir() if path.is_dir() and (path / "job.json").exists()]
    return sorted(job_ids, reverse=True)


def load_job(job_id: str) -> dict:
    paths = get_job_paths(job_id)
    if not paths["job"].exists():
        raise FileNotFoundError(f"Job nao encontrado: {job_id}")
    return load_json(paths["job"])


def save_job(job: dict) -> None:
    paths = get_job_paths(job["job_id"])
    save_json(paths["job"], job)


def is_pid_running(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def is_job_stop_requested(job_id: str) -> bool:
    try:
        job = load_job(job_id)
    except FileNotFoundError:
        return False
    return bool(job.get("stop_requested")) or str(job.get("status", "")).lower() in {"stop_requested", "stopping", "stopped"}


def request_stop_job(job_id: str) -> bool:
    job = load_job(job_id)
    if str(job.get("status", "")).lower() in {"completed", "failed", "stopped"}:
        append_job_event(job_id, "job_stop_ignored", status=job.get("status", ""))
        return False
    job["stop_requested"] = True
    job["status"] = "stopping"
    job["stop_requested_at"] = utc_now_iso()
    save_job(job)
    append_job_event(job_id, "job_stop_requested", run_pid=job.get("run_pid", 0))
    pid = int(job.get("run_pid", 0) or 0)
    if is_pid_running(pid):
        try:
            os.kill(pid, signal.SIGTERM)
            append_job_event(job_id, "job_signal_sent", signal="SIGTERM", run_pid=pid)
            time.sleep(1.5)
            if is_pid_running(pid):
                os.kill(pid, signal.SIGKILL)
                append_job_event(job_id, "job_signal_sent", signal="SIGKILL", run_pid=pid)
                job = load_job(job_id)
                job["status"] = "stopped"
                job["finished_at"] = utc_now_iso()
                job["run_pid"] = 0
                save_job(job)
            return True
        except OSError:
            append_job_event(job_id, "job_signal_failed", signal="SIGTERM", run_pid=pid)
    return False


def final_row_matches_job_goal(row: dict, goal: str) -> bool:
    return True


def filter_final_rows_for_job_goal(rows: list[dict], goal: str) -> list[dict]:
    return [row for row in rows if final_row_matches_job_goal(row, goal)]


def candidate_row_matches_job_goal(row: dict, goal: str) -> bool:
    if not extract_goal_specific_tokens(goal):
        return True
    return text_matches_goal(
        " ".join(
            [
                str(row.get("expanded_query", "")),
                str(row.get("base_term", "")),
                str(row.get("title", "")),
                str(row.get("snippet", "")),
            ]
        ),
        goal,
    )


def serialize_final_rows_csv(rows: list[dict]) -> str:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=final_record_fieldnames())
    writer.writeheader()
    for row in rows:
        writer.writerow({field: row.get(field, "") for field in final_record_fieldnames()})
    return output.getvalue()


def build_job_summary(job_id: str) -> dict[str, object]:
    paths = get_job_paths(job_id)
    job = load_json(paths["job"]) if paths["job"].exists() else {"job_id": job_id, "status": "unknown"}
    queries = load_csv_rows(paths["queries"])
    candidates = load_csv_rows(paths["candidates"])
    raw_rows = load_csv_rows(paths["raw"])
    final_rows = filter_final_rows_for_job_goal(load_csv_rows(paths["final"]), str(job.get("goal", "")))
    completed_queries = sum(1 for row in queries if row.get("status") == "completed")
    raw_unique_total = len(deduplicate([AdRecord(
        link=row.get("link", ""),
        anunciante=row.get("anunciante", ""),
        texto_anuncio=row.get("texto_anuncio", ""),
        data_coleta=row.get("data_coleta", ""),
        termo_busca=row.get("termo_busca", ""),
        fonte=row.get("fonte", ""),
    ) for row in raw_rows])[0])
    run_pid = int(job.get("run_pid", 0) or 0)
    return {
        "job_id": job_id,
        "status": job.get("status", "unknown"),
        "goal": job.get("goal", ""),
        "region": job.get("region", ""),
        "created_at": job.get("created_at", ""),
        "queries_total": len(queries),
        "queries_completed": completed_queries,
        "candidates_total": len(candidates),
        "raw_total": len(raw_rows),
        "raw_unique_total": raw_unique_total,
        "final_total": len(final_rows),
        "run_pid": run_pid,
        "runner_alive": is_pid_running(run_pid),
    }


def top_counts(values: list[str], limit: int = 10) -> list[dict[str, object]]:
    counts: dict[str, int] = {}
    for value in values:
        key = compact_whitespace(value)
        if not key:
            continue
        counts[key] = counts.get(key, 0) + 1
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return [{"label": label, "count": count} for label, count in ordered[:limit]]


def parse_iso_datetime(raw_value: str) -> datetime | None:
    value = (raw_value or "").strip()
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def analyze_job_health(job_id: str) -> dict:
    summary = build_job_summary(job_id)
    paths = get_job_paths(job_id)
    queries = load_csv_rows(paths["queries"])
    events = [json.loads(line) for line in paths["events"].read_text(encoding="utf-8").splitlines() if line.strip()] if paths["events"].exists() else []
    now = datetime.now(timezone.utc)
    last_event = events[-1] if events else {}
    last_event_ts = parse_iso_datetime(str(last_event.get("ts", "")))
    seconds_since_last_event = int((now - last_event_ts).total_seconds()) if last_event_ts else 10**9
    completed_queries = int(summary.get("queries_completed", 0) or 0)
    total_queries = int(summary.get("queries_total", 0) or 0)
    records_counts = [int(row.get("records_found", "0") or 0) for row in queries]
    zero_result_queries = sum(1 for value in records_counts if value == 0)
    status = str(summary.get("status", ""))
    last_event_name = str(last_event.get("event", ""))
    all_queries_done = total_queries > 0 and completed_queries >= total_queries
    in_finalization = all_queries_done and last_event_name == "query_completed"
    invite_progress_seen = any(str(item.get("event", "")) == "invite_validation_progress" for item in events[-40:])
    stale = status == "running" and seconds_since_last_event >= STALE_JOB_SECONDS
    stuck_finalization = status == "running" and invite_progress_seen and seconds_since_last_event >= STUCK_FINALIZATION_SECONDS
    low_yield = status == "running" and completed_queries >= 20 and (
        ((zero_result_queries / total_queries) if total_queries else 0.0) >= 0.9
    ) and int(summary.get("raw_unique_total", 0) or 0) <= 5
    blocked = stale or stuck_finalization
    return {
        "job_id": job_id,
        "status": status,
        "runner_alive": bool(summary.get("runner_alive")),
        "seconds_since_last_event": seconds_since_last_event,
        "last_event": last_event_name,
        "last_event_ts": str(last_event.get("ts", "")),
        "completed_queries": completed_queries,
        "total_queries": total_queries,
        "all_queries_done": all_queries_done,
        "zero_result_ratio": round((zero_result_queries / total_queries), 3) if total_queries else 0.0,
        "raw_unique_total": int(summary.get("raw_unique_total", 0) or 0),
        "final_total": int(summary.get("final_total", 0) or 0),
        "stale": stale,
        "stuck_finalization": stuck_finalization,
        "low_yield": low_yield,
        "blocked": blocked,
    }


def summarize_job_query_learning(job_id: str) -> dict:
    paths = get_job_paths(job_id)
    queries = load_csv_rows(paths["queries"])
    zero_rows = [row for row in queries if int(row.get("records_found", "0") or 0) == 0]
    positive_rows = [row for row in queries if int(row.get("records_found", "0") or 0) > 0]
    top_zero_terms = [label for label, _ in Counter(row.get("base_term", "") for row in zero_rows).most_common(6) if label]
    top_zero_cities = [label for label, _ in Counter(row.get("city", "") for row in zero_rows).most_common(6) if label]
    top_positive_terms = [label for label, _ in Counter(row.get("base_term", "") for row in positive_rows).most_common(6) if label]
    top_positive_cities = [label for label, _ in Counter(row.get("city", "") for row in positive_rows).most_common(6) if label]
    return {
        "job_id": job_id,
        "top_zero_terms": top_zero_terms,
        "top_zero_cities": top_zero_cities,
        "top_positive_terms": top_positive_terms,
        "top_positive_cities": top_positive_cities,
    }


def analyze_job_diagnostics(job_id: str) -> dict:
    paths = get_job_paths(job_id)
    queries = load_csv_rows(paths["queries"])
    run_log = paths["run_log"].read_text(encoding="utf-8", errors="ignore") if paths["run_log"].exists() else ""
    events = [json.loads(line) for line in paths["events"].read_text(encoding="utf-8").splitlines() if line.strip()] if paths["events"].exists() else []
    source_stats: list[dict] = []
    signals: list[str] = []
    recommendations: list[str] = []
    notes: list[str] = []

    preferred_order = ["facebook_groups", "ad_library", "google_dorks"]
    source_order = [source for source in preferred_order if any(row.get("source") == source for row in queries)]
    for source in source_order:
        rows = [row for row in queries if row.get("source") == source]
        if not rows:
            continue
        completed = sum(1 for row in rows if row.get("status") == "completed")
        failed = sum(1 for row in rows if row.get("status") == "failed")
        stopped = sum(1 for row in rows if row.get("status") == "stopped")
        candidates_total = sum(int(row.get("candidates_found", "0") or 0) for row in rows)
        records_total = sum(int(row.get("records_found", "0") or 0) for row in rows)
        zero_completed = sum(1 for row in rows if row.get("status") == "completed" and int(row.get("records_found", "0") or 0) == 0)
        zero_ratio = round((zero_completed / completed), 3) if completed else 0.0
        stat = {
            "source": source,
            "queries_total": len(rows),
            "completed": completed,
            "failed": failed,
            "stopped": stopped,
            "candidates_total": candidates_total,
            "records_total": records_total,
            "zero_ratio": zero_ratio,
        }
        source_stats.append(stat)

        if completed >= 5 and candidates_total == 0:
            signals.append(f"{source}:search_weak")
            recommendations.append(f"{source} não está achando candidatos úteis; reduzir prioridade ou revisar a query dessa fonte.")
            notes.append(f"{source} zerou candidatos nas queries concluídas.")
        elif completed >= 5 and candidates_total > 0 and records_total == 0:
            signals.append(f"{source}:conversion_weak")
            recommendations.append(f"{source} acha candidatos, mas não converte em links; revisar ranking, páginas abertas ou extração.")
            notes.append(f"{source} achou candidatos, mas não extraiu links.")
        elif completed >= 5 and zero_ratio >= 0.9:
            signals.append(f"{source}:low_yield")
            recommendations.append(f"{source} está com rendimento baixo nesta rodada; variar cidades/termos ou deixar como secundária.")
            notes.append(f"{source} está com zero_ratio={zero_ratio}.")

    normalized_log = normalize_identity_text(run_log)
    pattern_counts = {
        "google_blocked": normalized_log.count("google_blocked") + normalized_log.count("unusual traffic") + normalized_log.count("sorry"),
        "goto_timeout": normalized_log.count("goto_timeout") + normalized_log.count("timeout ao abrir"),
        "arkose": normalized_log.count("arkose") + normalized_log.count("matchkey"),
        "facebook_not_found": normalized_log.count("not found"),
        "query_failed": sum(1 for event in events if str(event.get("event", "")) == "query_failed"),
    }
    if pattern_counts["google_blocked"] > 0:
        signals.append("google:block_detected")
        recommendations.append("Google está bloqueando nesta máquina; manter como fonte secundária e preferir fallback/Bing.")
        notes.append("Google apresentou bloqueio de SERP.")
    if pattern_counts["goto_timeout"] > 0:
        signals.append("navigation:timeouts")
        recommendations.append("Há timeouts de navegação; revisar waits e reduzir caminhos pesados.")
        notes.append("Foram detectados timeouts de navegação.")
    if pattern_counts["arkose"] > 0:
        signals.append("facebook:arkose")
        recommendations.append("Fluxos autenticados do Facebook ainda podem cair em verificação; preferir storage_state válido.")
        notes.append("Houve sinal de Arkose/MatchKey nos logs.")

    return {
        "job_id": job_id,
        "source_stats": source_stats,
        "signals": signals,
        "pattern_counts": pattern_counts,
        "recommendations": recommendations[:6],
        "notes": notes[:6],
    }


def should_replace_low_yield_job(health: dict) -> bool:
    return (
        bool(health.get("low_yield"))
        and int(health.get("completed_queries", 0) or 0) >= LOW_YIELD_REPLACE_MIN_COMPLETED
        and float(health.get("zero_result_ratio", 0.0) or 0.0) >= LOW_YIELD_REPLACE_MIN_ZERO_RATIO
        and int(health.get("raw_unique_total", 0) or 0) <= LOW_YIELD_REPLACE_MAX_UNIQUES
    )


def build_supervisor_metrics() -> dict:
    job_ids = list_job_ids()
    summaries = [build_job_summary(job_id) for job_id in job_ids]
    running_jobs = [item for item in summaries if str(item.get("status")) == "running"]
    running_job_health = [analyze_job_health(item["job_id"]) for item in running_jobs]
    running_job_diagnostics = [analyze_job_diagnostics(item["job_id"]) for item in running_jobs]
    recent_analysis_jobs = [
        item["job_id"]
        for item in summaries
        if str(item.get("status")) in {"running", "stopped", "failed", "completed"} and int(item.get("queries_total", 0) or 0) > 0
    ][:3]
    recent_job_diagnostics = [analyze_job_diagnostics(job_id) for job_id in recent_analysis_jobs]
    history_rows = load_csv_rows(RESULTS_HISTORY_FILE)
    final_rows = load_csv_rows(RESULTS_FILE)
    history_records = [AdRecord(**row) for row in history_rows]
    unique_history, _ = deduplicate(history_records)
    source_values = [row.get("fonte", "") for row in history_rows]
    term_values = [row.get("termo_busca", "").split(" | group_search:")[0] for row in history_rows]
    city_values: list[str] = []
    for term in term_values:
        normalized = normalize_identity_text(term)
        for city in US_HOTSPOT_CITIES + US_STATE_CAPITALS + US_COMMON_CITIES:
            if normalize_identity_text(city) in normalized:
                city_values.append(city)
                break
    return {
        "jobs_total": len(summaries),
        "running_jobs": len(running_jobs),
        "history_total": len(history_rows),
        "history_unique_total": len(unique_history),
        "final_total": len(final_rows),
        "top_sources": top_counts(source_values, limit=6),
        "top_terms": top_counts(term_values, limit=10),
        "top_cities": top_counts(city_values, limit=10),
        "running_job_ids": [item["job_id"] for item in running_jobs],
        "running_job_health": running_job_health,
        "running_job_diagnostics": running_job_diagnostics,
        "recent_job_diagnostics": recent_job_diagnostics,
    }


def build_inspector_answers(metrics: dict) -> list[dict[str, str]]:
    answers: list[dict[str, str]] = []
    running_health = metrics.get("running_job_health", [])
    running_diagnostics = metrics.get("running_job_diagnostics", [])
    recent_diagnostics = metrics.get("recent_job_diagnostics", [])
    top_cities = metrics.get("top_cities", [])
    top_terms = metrics.get("top_terms", [])

    waste_parts: list[str] = []
    low_yield_jobs = [item for item in running_health if item.get("low_yield")]
    if low_yield_jobs:
        worst = sorted(low_yield_jobs, key=lambda item: (-float(item.get("zero_result_ratio", 0.0) or 0.0), int(item.get("raw_unique_total", 0) or 0)))[0]
        waste_parts.append(
            f"Job {worst['job_id']} está ruim: zero_ratio={worst['zero_result_ratio']} com {worst['raw_unique_total']} únicos."
        )
    for diagnostics in running_diagnostics[:2]:
        weak_sources = [stat["source"] for stat in diagnostics.get("source_stats", []) if int(stat.get("completed", 0) or 0) >= 5 and int(stat.get("records_total", 0) or 0) == 0]
        if weak_sources:
            waste_parts.append(f"Fontes sem retorno neste job: {', '.join(weak_sources)}.")
            break
    if not waste_parts and recent_diagnostics:
        recent = recent_diagnostics[0]
        weak_sources = [stat["source"] for stat in recent.get("source_stats", []) if int(stat.get("completed", 0) or 0) >= 5 and int(stat.get("records_total", 0) or 0) == 0]
        if weak_sources:
            waste_parts.append(f"No job recente {recent.get('job_id', '')}, as fontes sem retorno foram: {', '.join(weak_sources)}.")
    if waste_parts:
        answers.append(
            {
                "question": "O que está desperdiçando tempo agora?",
                "answer": " ".join(waste_parts),
            }
        )

    win_parts: list[str] = []
    if top_cities:
        win_parts.append(f"Cidades mais fortes: {', '.join(item['label'] for item in top_cities[:4])}.")
    if top_terms:
        win_parts.append(f"Padrões que mais aparecem: {', '.join(item['label'] for item in top_terms[:4])}.")
    if win_parts:
        answers.append(
            {
                "question": "O que ainda vale explorar?",
                "answer": " ".join(win_parts),
            }
        )

    next_change = "Reduzir a matriz cidade x termo com histórico de rendimento e parar jobs de baixo rendimento mais cedo."
    if running_diagnostics:
        for diagnostics in running_diagnostics:
            if any(stat.get("source") == "facebook_groups" and int(stat.get("candidates_total", 0) or 0) > 0 and int(stat.get("records_total", 0) or 0) == 0 for stat in diagnostics.get("source_stats", [])):
                next_change = "Melhorar ranking e coleta profunda de Facebook Groups, porque candidatos existem mas a conversão está baixa."
                break
    answers.append(
        {
            "question": "Qual a próxima mudança de código mais útil?",
            "answer": next_change,
        }
    )
    return answers[:3]


def summarize_learning_for_term_generation(learning: dict, limit: int = 24) -> tuple[list[str], list[str]]:
    term_stats = learning.get("term_stats", {})
    expanded_query_stats = learning.get("expanded_query_stats", {})
    avoid_terms: list[str] = []
    winning_patterns: list[str] = []
    seen_avoid: set[str] = set()
    seen_winning: set[str] = set()

    ranked_terms = sorted(
        term_stats.items(),
        key=lambda item: (
            -float(item[1].get("records", 0.0) or 0.0),
            -float(item[1].get("candidates", 0.0) or 0.0),
            -float(item[1].get("completed", 0.0) or 0.0),
            item[0],
        ),
    )
    for term_key, stats in ranked_terms:
        completed = float(stats.get("completed", 0.0) or 0.0)
        candidates = float(stats.get("candidates", 0.0) or 0.0)
        records = float(stats.get("records", 0.0) or 0.0)
        if records > 0 and term_key not in seen_winning:
            seen_winning.add(term_key)
            winning_patterns.append(term_key)
        if ((completed >= 1 and records > 0) or (completed >= 2 and candidates >= 3)) and term_key not in seen_avoid:
            seen_avoid.add(term_key)
            avoid_terms.append(term_key)
        if len(avoid_terms) >= limit and len(winning_patterns) >= limit:
            break

    ranked_queries = sorted(
        expanded_query_stats.items(),
        key=lambda item: (
            -float(item[1].get("records", 0.0) or 0.0),
            -float(item[1].get("candidates", 0.0) or 0.0),
            -float(item[1].get("completed", 0.0) or 0.0),
            item[0],
        ),
    )
    for query_key, stats in ranked_queries:
        completed = float(stats.get("completed", 0.0) or 0.0)
        candidates = float(stats.get("candidates", 0.0) or 0.0)
        records = float(stats.get("records", 0.0) or 0.0)
        if records > 0 and query_key not in seen_winning:
            seen_winning.add(query_key)
            winning_patterns.append(query_key)
        if ((completed >= 1 and records > 0) or (completed >= 2 and candidates >= 3)) and query_key not in seen_avoid:
            seen_avoid.add(query_key)
            avoid_terms.append(query_key)
        if len(avoid_terms) >= limit and len(winning_patterns) >= limit:
            break

    return avoid_terms[:limit], winning_patterns[:limit]


def call_openai_generate_city_base_terms(
    city: str,
    goal: str,
    region: str,
    source: str,
    model: str,
    api_key: str,
    base_terms: list[str],
    avoid_terms: list[str],
    winning_patterns: list[str],
    max_terms: int = AI_CITY_EXPLORATION_TERMS,
) -> list[str]:
    city_clean = compact_whitespace(city)
    city_key = normalize_search_term_key(city_clean)
    prompt = (
        "Gere apenas JSON valido com a chave \"base_terms\" contendo uma lista de termos base (sem cidade) para novas buscas. "
        "Voce tem liberdade criativa para propor direcoes novas e mais inteligentes. "
        "Nao repita termos muito parecidos com os termos bloqueados. "
        "Use os padroes vencedores como inspiracao sem copiar a frase. "
        "Nao inclua cidade, operadores de busca, URLs, aspas nem dorks. "
        "Retorne somente JSON.\n\n"
        f"Cidade alvo: {city_clean}\n"
        f"Objetivo: {goal}\n"
        f"Regiao: {region}\n"
        f"Fonte: {source}\n"
        f"Termos atuais: {json.dumps(base_terms[:20], ensure_ascii=False)}\n"
        f"Padroes vencedores (abstrair, nao copiar): {json.dumps(winning_patterns[:12], ensure_ascii=False)}\n"
        f"Termos/queries bloqueados para evitar repeticao: {json.dumps(avoid_terms[:25], ensure_ascii=False)}\n"
        "IDIOMA: gere termos no idioma principal da cidade alvo. Cidades dos EUA sem indicacao de audiencia lusofona → ingles. Cidades do Brasil → portugues.\n"
    )
    payload = {"model": model, "input": prompt, "max_output_tokens": 1200}
    if model.startswith("gpt-5"):
        payload["reasoning"] = {"effort": "low"}
    request = Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urlopen(request, timeout=60) as response:
        response_payload = json.loads(response.read().decode("utf-8"))

    text = extract_response_text(response_payload)
    parsed = parse_json_response_text(text)
    raw_terms = parsed.get("base_terms", parsed.get("terms", []))
    if not isinstance(raw_terms, list):
        return []

    blocked_keys = {normalize_search_term_key(item) for item in avoid_terms if compact_whitespace(item)}
    seen: set[str] = set()
    terms: list[str] = []
    for item in raw_terms:
        term = compact_whitespace(str(item))
        if not term:
            continue
        lower_term = term.lower()
        if any(token in lower_term for token in ["site:", "http://", "https://", "facebook.com/", "chat.whatsapp.com", "wa.me", "\"", "'"]):
            continue
        term_key = normalize_search_term_key(term)
        if not term_key:
            continue
        if city_key and city_key in term_key:
            continue
        if term_key in blocked_keys or term_key in seen:
            continue
        seen.add(term_key)
        terms.append(term)
        if len(terms) >= max_terms:
            break
    return terms


def plan_queries_for_job(job: dict) -> list[QueryRow]:
    queries: list[QueryRow] = []
    learning = collect_historical_query_learning()
    seen_queries: set[str] = set()
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    ai_model = str(job.get("ai_model", "gpt-5-mini"))
    goal = compact_whitespace(str(job.get("goal", "")))
    has_goal_tokens = bool(extract_goal_specific_tokens(goal))
    literal_location_goal = bool(job.get("literal_location_goal")) or is_location_like_goal(goal) or is_literal_phrase_goal(goal)
    terms_per_city = max(1, min(MAX_TERMS_PER_SEARCH, int(job.get("terms_per_city", DEFAULT_TERMS_PER_CITY) or DEFAULT_TERMS_PER_CITY)))
    avoid_terms, winning_patterns = summarize_learning_for_term_generation(learning)
    ai_city_cache: dict[tuple[str, str], list[str]] = {}
    ai_city_calls = 0
    for round_index in range(1, int(job.get("rounds", 1)) + 1):
        for source in job.get("sources", []):
            for city in job.get("cities", []):
                city_text = str(city)
                source_text = str(source)
                requested_terms = choose_base_terms_for_city(
                    city_text,
                    [str(item) for item in job.get("base_terms", [])],
                    learning,
                    limit=max(6, terms_per_city + 2),
                    goal=goal,
                )
                anchor_terms = [] if has_goal_tokens else RECALL_ANCHOR_TERMS.get(str(job.get("region", "eua")), RECALL_ANCHOR_TERMS.get("brasil", []))
                prioritized_terms: list[str] = []
                prioritized_seen: set[str] = set()
                for term in requested_terms + anchor_terms:
                    key = normalize_search_term_key(term)
                    if not key or key in prioritized_seen:
                        continue
                    prioritized_seen.add(key)
                    prioritized_terms.append(term)
                target_terms = max(1, terms_per_city)
                planned_for_city: list[QueryRow] = []
                seen_term_keys: set[str] = set()

                def try_add_term(base_term: str, relaxed: bool = False) -> bool:
                    expanded_query = build_query_text(city_text, base_term)
                    query_identity = build_query_identity(source_text, expanded_query)
                    term_key = normalize_search_term_key(base_term)
                    if term_key in seen_term_keys:
                        return False
                    row = QueryRow(
                        job_id=job["job_id"],
                        query_id=uuid4().hex,
                        round=round_index,
                        source=source_text,
                        city=city_text,
                        base_term=base_term,
                        expanded_query=expanded_query,
                        status="planned",
                        candidates_found=0,
                        records_found=0,
                    )
                    if query_identity in seen_queries:
                        return False
                    if should_skip_repeated_query(expanded_query, learning, relaxed=relaxed):
                        return False
                    seen_queries.add(query_identity)
                    seen_term_keys.add(term_key)
                    planned_for_city.append(row)
                    return True

                for base_term in prioritized_terms:
                    try_add_term(base_term, relaxed=False)
                    if len(planned_for_city) >= target_terms:
                        break

                needs_exploration = len(planned_for_city) < target_terms
                if (
                    needs_exploration
                    and api_key
                    and source_text == "facebook_groups"
                    and bool(job.get("allow_ai_city_terms", True))
                    and not literal_location_goal
                    and ai_city_calls < MAX_AI_CITY_EXPLORATION_CALLS
                ):
                    cache_key = (source_text, normalize_search_term_key(city_text))
                    ai_terms = ai_city_cache.get(cache_key)
                    if ai_terms is None:
                        try:
                            ai_terms = call_openai_generate_city_base_terms(
                                city_text,
                                goal,
                                str(job.get("region", "eua")),
                                source_text,
                                ai_model,
                                api_key,
                                requested_terms,
                                avoid_terms,
                                winning_patterns,
                                max_terms=AI_CITY_EXPLORATION_TERMS,
                            )
                        except Exception:
                            ai_terms = []
                        ai_city_cache[cache_key] = ai_terms
                        ai_city_calls += 1
                    for base_term in ai_terms:
                        try_add_term(base_term, relaxed=True)
                        if len(planned_for_city) >= target_terms:
                            break

                if len(planned_for_city) < target_terms:
                    exploratory_pool = [str(item) for item in job.get("base_terms", [])] + build_goal_base_terms(goal, str(job.get("region", "eua")), limit=AI_CITY_EXPLORATION_TERMS)
                    if not has_goal_tokens and not literal_location_goal:
                        exploratory_pool.extend(
                            expand_base_terms_by_clusters(
                                requested_terms + [str(item) for item in job.get("base_terms", [])] + build_default_base_terms(str(job.get("region", "eua"))),
                                limit=AI_CITY_EXPLORATION_TERMS,
                            )
                        )
                    for base_term in exploratory_pool:
                        try_add_term(base_term, relaxed=True)
                        if len(planned_for_city) >= target_terms:
                            break

                if not planned_for_city:
                    for base_term in requested_terms:
                        if try_add_term(base_term, relaxed=True):
                            break
                queries.extend(planned_for_city)
    return queries


def interleave_queries_by_source(queries: list[QueryRow]) -> list[QueryRow]:
    buckets: dict[str, list[QueryRow]] = {}
    source_order: list[str] = []
    for query in queries:
        if query.source not in buckets:
            buckets[query.source] = []
            source_order.append(query.source)
        buckets[query.source].append(query)

    ordered: list[QueryRow] = []
    while True:
        moved = False
        for source in source_order:
            bucket = buckets[source]
            if not bucket:
                continue
            ordered.append(bucket.pop(0))
            moved = True
        if not moved:
            break
    return ordered


def get_city_seed_list(region: str, city_strategy: str) -> list[str]:
    if region != "eua":
        return []

    cities: list[str] = []
    if city_strategy in {"hotspots", "hotspots+capitals"}:
        cities.extend(US_HOTSPOT_CITIES)
    if city_strategy in {"capitals", "hotspots+capitals"}:
        cities.extend(US_STATE_CAPITALS)
    if city_strategy == "all":
        cities.extend(US_HOTSPOT_CITIES)
        cities.extend(US_STATE_CAPITALS)
        cities.extend(US_COMMON_CITIES)

    unique: list[str] = []
    seen: set[str] = set()
    for city in cities:
        key = city.lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(city)
    return unique


def summarize_cluster_history(records: Iterable[AdRecord]) -> dict[str, int]:
    cluster_counts = {
        "miami": 0,
        "orlando": 0,
        "new_york": 0,
        "new_jersey": 0,
        "boston": 0,
        "texas": 0,
        "classificados": 0,
        "emprego": 0,
        "maes": 0,
        "imigracao": 0,
        "servicos": 0,
    }
    for record in records:
        base_term = normalize_identity_text(record.termo_busca.split(" | group_search:")[0])
        if "miami" in base_term:
            cluster_counts["miami"] += 1
        if "orlando" in base_term:
            cluster_counts["orlando"] += 1
        if "new york" in base_term or "nova york" in base_term:
            cluster_counts["new_york"] += 1
        if "new jersey" in base_term or "jersey city" in base_term:
            cluster_counts["new_jersey"] += 1
        if "boston" in base_term:
            cluster_counts["boston"] += 1
        if "texas" in base_term or "houston" in base_term or "dallas" in base_term:
            cluster_counts["texas"] += 1
        if any(token in base_term for token in ["usados", "móveis", "moveis", "venda", "compra", "classificados"]):
            cluster_counts["classificados"] += 1
        if any(token in base_term for token in ["emprego", "trabalho", "jobs", "restaurant", "restaurants"]):
            cluster_counts["emprego"] += 1
        if any(token in base_term for token in ["mães", "maes", "mãe", "mãe", "support", "apoio"]):
            cluster_counts["maes"] += 1
        if any(token in base_term for token in ["imigração", "imigracao", "visto", "ssn", "green card", "document"]):
            cluster_counts["imigracao"] += 1
        if any(token in base_term for token in ["serviço", "servico", "serviços", "services", "cleaning", "construction", "tax"]):
            cluster_counts["servicos"] += 1
    return cluster_counts


def derive_expansion_targets(cluster_counts: dict[str, int], city_strategy: str) -> list[str]:
    ranked = [cluster for cluster, total in sorted(cluster_counts.items(), key=lambda item: (-item[1], item[0])) if total > 0]
    expansion_map = {
        "miami": ["Doral", "Hialeah", "Fort Lauderdale", "Pompano Beach", "Boca Raton", "Weston"],
        "orlando": ["Kissimmee", "Tampa", "Miami", "Jacksonville"],
        "new_york": ["Newark", "Jersey City", "Union City", "Elizabeth", "Boston"],
        "new_jersey": ["Newark", "Jersey City", "Union City", "Elizabeth", "New York"],
        "boston": ["Cambridge", "Quincy", "Framingham", "Brockton", "Providence"],
        "texas": ["Houston", "Dallas", "Austin", "San Antonio"],
        "classificados": ["emprego", "aluguel", "quarto", "móveis", "carros"],
        "emprego": ["restaurantes", "construção", "limpeza", "serviços", "hospitality"],
        "maes": ["escola", "crianças", "apoio", "família", "igreja"],
        "imigracao": ["vistos", "green card", "SSN", "documentos", "recém chegados"],
        "servicos": ["tax", "cleaning", "construction", "notary", "translation"],
    }
    expansions: list[str] = []
    seen: set[str] = set()
    for cluster in ranked:
        for target in expansion_map.get(cluster, []):
            normalized = target.lower()
            if normalized in seen:
                continue
            seen.add(normalized)
            expansions.append(target)
    if city_strategy == "capitals":
        for city in US_STATE_CAPITALS:
            normalized = city.lower()
            if normalized in seen:
                continue
            seen.add(normalized)
            expansions.append(city)
    return expansions[:25]


def resolve_search_terms(
    cli_terms: list[str] | None,
    terms_file: str | None,
    region: str,
) -> list[str]:
    terms: list[str] = []

    if cli_terms:
        terms.extend(cli_terms)

    if terms_file:
        path = Path(terms_file)
        if not path.exists():
            raise FileNotFoundError(f"Arquivo de termos nao encontrado: {path}")
        file_terms = [
            line.strip()
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        terms.extend(file_terms)

    if not terms:
        return DEFAULT_SEARCH_TERMS[region][:]

    unique_terms: list[str] = []
    seen: set[str] = set()
    for term in terms:
        normalized = compact_whitespace(term)
        key = normalize_search_term_key(normalized)
        if not normalized or key in seen:
            continue
        seen.add(key)
        unique_terms.append(normalized)
    return unique_terms


def parse_cookie_expiry(raw_value: str) -> float | None:
    value = (raw_value or "").strip()
    if not value or value.lower() == "session":
        return None
    try:
        return float(value)
    except ValueError:
        pass
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.timestamp()
    except ValueError:
        return None


def normalize_same_site(raw_value: str) -> str | None:
    value = (raw_value or "").strip().lower()
    if value == "lax":
        return "Lax"
    if value == "strict":
        return "Strict"
    if value == "none":
        return "None"
    return None


def load_cookies_file(path_str: str) -> list[dict]:
    path = Path(path_str)
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return []

    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        payload = None

    cookies: list[dict] = []
    if isinstance(payload, list):
        for item in payload:
            if not isinstance(item, dict):
                continue
            cookie = {
                "name": item.get("name", ""),
                "value": item.get("value", ""),
                "domain": item.get("domain", ""),
                "path": item.get("path", "/"),
            }
            expires = item.get("expires") or item.get("expiresAt")
            parsed_expires = parse_cookie_expiry(str(expires or ""))
            if parsed_expires is not None:
                cookie["expires"] = parsed_expires
            same_site = normalize_same_site(str(item.get("sameSite", "")))
            if same_site:
                cookie["sameSite"] = same_site
            if "httpOnly" in item:
                cookie["httpOnly"] = bool(item["httpOnly"])
            if "secure" in item:
                cookie["secure"] = bool(item["secure"])
            if cookie["name"] and cookie["domain"]:
                cookies.append(cookie)
        return cookies

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = re.split(r"\t+", line)
        if len(parts) < 4:
            parts = re.split(r"\s{2,}", line)
        if len(parts) < 4:
            continue
        name = parts[0].strip()
        value = parts[1].strip()
        domain = parts[2].strip()
        path_value = parts[3].strip() or "/"
        expires = parts[4].strip() if len(parts) > 4 else ""
        if len(parts) >= 9:
            http_only_raw = parts[6].strip()
            secure_raw = parts[7].strip()
            same_site_raw = parts[8].strip()
        elif len(parts) >= 8:
            # Space-separated browser exports often omit empty columns, so a single checkmark here
            # means secure=true and httpOnly was blank.
            http_only_raw = ""
            secure_raw = parts[6].strip()
            same_site_raw = parts[7].strip()
        else:
            http_only_raw = ""
            secure_raw = ""
            same_site_raw = ""

        http_only = http_only_raw.lower() in {"✓", "true", "1"}
        secure = secure_raw.lower() in {"✓", "true", "1"}
        same_site = normalize_same_site(same_site_raw)

        cookie = {
            "name": name,
            "value": value,
            "domain": domain,
            "path": path_value,
            "httpOnly": http_only,
            "secure": secure,
        }
        parsed_expires = parse_cookie_expiry(expires)
        if parsed_expires is not None:
            cookie["expires"] = parsed_expires
        if same_site:
            cookie["sameSite"] = same_site
        if name and domain:
            cookies.append(cookie)
    return cookies


async def create_context(
    browser: Browser,
    region: str,
    cookies: list[dict] | None = None,
    storage_state_path: str | None = None,
) -> BrowserContext:
    profile = LOCATION_PROFILES[region]
    storage_state_value = storage_state_path or None
    context = await browser.new_context(
        locale=profile["locale"],
        user_agent=USER_AGENT,
        geolocation=profile["geolocation"],
        permissions=["geolocation"],
        timezone_id=profile["timezone_id"],
        viewport={"width": 1440, "height": 2200},
        color_scheme="light",
        storage_state=storage_state_value,
    )
    await context.route(
        "**/*",
        lambda route: route.abort() if route.request.resource_type in BLOCKED_RESOURCE_TYPES else route.continue_(),
    )
    if cookies:
        await context.add_cookies(cookies)
    return context


async def facebook_login(context: BrowserContext, logger: logging.Logger) -> None:
    email = os.environ.get("FB_EMAIL", "").strip()
    password = os.environ.get("FB_PASSWORD", "").strip()
    if not email or not password:
        raise RuntimeError("FB_EMAIL e FB_PASSWORD sao obrigatorios para --facebook-login.")

    page = await context.new_page()
    try:
        print_progress("facebook_login_start")
        await page.goto("https://www.facebook.com/login", wait_until="load", timeout=DEFAULT_TIMEOUT_MS)
        await page.locator('input[name="email"]').fill(email)
        await page.locator('input[name="pass"]').fill(password)
        login_selectors = [
            'button[name="login"]',
            'input[type="submit"]',
            'button[type="submit"]',
            'button:has-text("Entrar")',
            'button:has-text("Log in")',
        ]
        login_clicked = False
        for selector in login_selectors:
            locator = page.locator(selector).first
            try:
                if await locator.is_visible(timeout=1500):
                    await locator.click()
                    login_clicked = True
                    break
            except Exception:
                continue
        if not login_clicked:
            await page.keyboard.press("Enter")
        await page.wait_for_timeout(3000)

        pre_otp_body = compact_whitespace(await page.locator("body").inner_text())
        print_progress(
            "facebook_login_after_submit",
            url=page.url,
            title=await page.title(),
            body_sample=pre_otp_body[:1200],
        )

        otp_inputs = [
            'input[autocomplete="one-time-code"]',
            'input[name="approvals_code"]',
            'input[name="code"]',
            'input[type="tel"]',
        ]
        otp_locator = None
        otp_selector = ""
        for selector in otp_inputs:
            locator = page.locator(selector).first
            try:
                if await locator.is_visible(timeout=1500):
                    otp_locator = locator
                    otp_selector = selector
                    break
            except Exception:
                continue

        print_progress(
            "facebook_login_otp_detection",
            url=page.url,
            title=await page.title(),
            otp_detected=otp_locator is not None,
            otp_selector=otp_selector,
        )

        if otp_locator is not None:
            code = input("Facebook 2FA code: ").strip()
            if not code:
                raise RuntimeError("Codigo 2FA vazio.")
            await otp_locator.fill(code)
            submit_candidates = [
                'button:has-text("Continue")',
                'button:has-text("Continuar")',
                'button[type="submit"]',
                'input[type="submit"]',
            ]
            submitted = False
            for selector in submit_candidates:
                locator = page.locator(selector).first
                try:
                    if await locator.is_visible(timeout=1000):
                        await locator.click()
                        submitted = True
                        break
                except Exception:
                    continue
            if not submitted:
                await page.keyboard.press("Enter")
            await page.wait_for_timeout(4000)
            post_otp_body = compact_whitespace(await page.locator("body").inner_text())
            print_progress(
                "facebook_login_after_otp",
                url=page.url,
                title=await page.title(),
                body_sample=post_otp_body[:1200],
            )

        body = await page.locator("body").inner_text()
        final_body = compact_whitespace(body)
        final_url = page.url
        print_progress(
            "facebook_login_final_state",
            url=final_url,
            title=await page.title(),
            body_sample=final_body[:1200],
        )

        lower_url = final_url.lower()
        lower_body = final_body.lower()
        if any(marker in lower_url for marker in ["checkpoint", "two_step_verification", "authentication"]):
            raise RuntimeError(f"Facebook bloqueou o login em fluxo de verificacao: {final_url}")
        if "arkose" in lower_body or "matchkey" in lower_body:
            raise RuntimeError("Facebook apresentou desafio Arkose/MatchKey em vez de concluir o login.")
        if "Entrar" in body or "Log in" in body:
            raise RuntimeError("Login no Facebook nao foi concluido.")
        if not any(marker in lower_body for marker in ["marketplace", "amigos", "friends", "messenger", "feed"]):
            raise RuntimeError(f"Login do Facebook terminou em estado nao confiavel: {final_url}")
        print_progress("facebook_login_ok")
    except Exception as exc:
        logger.exception("Falha no login do Facebook: %s", exc)
        raise
    finally:
        await page.close()


async def retry_goto(page: Page, url: str, logger: logging.Logger) -> None:
    last_error: Exception | None = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            print_progress("goto_start", url=url, tentativa=attempt)
            await page.goto(url, wait_until="domcontentloaded", timeout=DEFAULT_TIMEOUT_MS)
            await random_delay(0.1, 0.25)
            await wait_for_results(page)
            print_progress("goto_ok", url=url, tentativa=attempt)
            return
        except TimeoutError as exc:
            last_error = exc
            logger.error("Timeout ao abrir %s (tentativa %s/%s)", url, attempt, MAX_RETRIES)
            print_progress("goto_timeout", url=url, tentativa=attempt)
            await random_delay(0.15, 0.4)
    raise RuntimeError(f"Falha ao abrir {url}") from last_error


async def retry_goto_simple(
    page: Page,
    url: str,
    logger: logging.Logger,
    source: str,
    timeout_ms: int = FAST_GOTO_TIMEOUT_MS,
    max_retries: int = MAX_RETRIES,
) -> None:
    last_error: Exception | None = None
    for attempt in range(1, max(1, max_retries) + 1):
        try:
            print_progress("goto_start", fonte=source, url=url, tentativa=attempt)
            await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            await page.wait_for_selector("body", timeout=FAST_BODY_TIMEOUT_MS)
            print_progress("goto_ok", fonte=source, url=url, tentativa=attempt)
            return
        except TimeoutError as exc:
            last_error = exc
            logger.error("Timeout ao abrir %s [%s] (tentativa %s/%s)", url, source, attempt, max(1, max_retries))
            print_progress("goto_timeout", fonte=source, url=url, tentativa=attempt)
            await random_delay(0.15, 0.4)
    raise RuntimeError(f"Falha ao abrir {url}") from last_error


async def wait_for_cards(page: Page) -> None:
    for selector in AD_CARD_SELECTORS:
        try:
            await page.wait_for_selector(selector, timeout=12_000)
            return
        except TimeoutError:
            continue
    raise TimeoutError("Nenhum card de anuncio encontrado")


async def wait_for_results(page: Page) -> None:
    try:
        await wait_for_cards(page)
        return
    except TimeoutError:
        pass

    markers = [
        "text=/Library ID:/i",
        "text=See ad details",
        "text=See summary details",
        "text=/results/i",
    ]
    for marker in markers:
        try:
            await page.wait_for_selector(marker, timeout=15_000)
            return
        except TimeoutError:
            continue
    raise TimeoutError("Nenhum resultado de anuncio detectado na pagina")


async def dismiss_dialogs(page: Page) -> None:
    candidates = [
        "button:has-text('Permitir todos os cookies')",
        "button:has-text('Allow all cookies')",
        "button:has-text('Agora não')",
        "button:has-text('Not Now')",
        '[aria-label="Close"]',
    ]
    for selector in candidates:
        try:
            locator = page.locator(selector).first
            if await locator.count() == 0:
                continue
            if await locator.is_visible(timeout=DIALOG_TIMEOUT_MS):
                await locator.click(timeout=DIALOG_TIMEOUT_MS)
                await random_delay(0.02, 0.08)
        except Exception:
            continue


async def collect_cards(page: Page) -> list:
    for selector in AD_CARD_SELECTORS:
        cards = await page.locator(selector).all()
        if cards:
            return cards
    return []


async def collect_card_blocks(page: Page) -> list[dict[str, str]]:
    return await page.evaluate(
        """
        () => {
          const elements = Array.from(document.querySelectorAll('div, section, article'));
          const results = [];
          const seen = new Set();

          for (const el of elements) {
            const text = (el.innerText || '').replace(/\\s+/g, ' ').trim();
            if (!text.includes('Library ID:')) continue;
            if (!(text.includes('See ad details') || text.includes('See summary details'))) continue;
            if (text.length < 80) continue;

            const childHasMarker = Array.from(el.children).some((child) => {
              const childText = (child.innerText || '').replace(/\\s+/g, ' ').trim();
              return childText.includes('Library ID:');
            });
            if (childHasMarker) continue;

            const key = text.slice(0, 400);
            if (seen.has(key)) continue;
            seen.add(key);
            results.push({ text, html: el.outerHTML || '' });
          }

          return results;
        }
        """
    )


async def collect_page_links(page: Page) -> list[dict[str, str]]:
    return await page.evaluate(
        f"""
        () => {{
          const normalize = (value) => (value || '').replace(/\\s+/g, ' ').trim();
          const results = [];
          const seen = new Set();

          for (const a of document.querySelectorAll('a[href]')) {{
            const href = a.href || '';
            if (!href) continue;

            const text = normalize(a.textContent || '').slice(0, {PAGE_LINK_TEXT_LIMIT});
            const container = a.closest('[role="article"], article, section, li, div[role="main"], div[role="feed"]');
            const contextText = normalize((container && container.textContent) || '').slice(0, {PAGE_LINK_CONTEXT_LIMIT});
            const dedupeKey = `${{href}}|${{text}}|${{contextText.slice(0, 160)}}`;
            if (seen.has(dedupeKey)) continue;
            seen.add(dedupeKey);
            results.push({{
              text,
              href,
              context_text: contextText,
            }});
          }}

          return results;
        }}
        """
    )


async def collect_facebook_group_search_entries(page: Page) -> list[dict[str, str]]:
    return await page.evaluate(
        f"""
        () => {{
          const normalize = (value) => (value || '').replace(/\\s+/g, ' ').trim();
          const results = [];
          const seen = new Set();

          const pickContainer = (anchor) => {{
            let node = anchor;
            let best = anchor;
            for (let depth = 0; depth < 7 && node; depth += 1, node = node.parentElement) {{
              const text = normalize(node.textContent || '');
              if (!text) continue;
              if (text.length >= 40 && text.length <= {PAGE_LINK_CONTEXT_LIMIT}) {{
                best = node;
              }}
              const role = (node.getAttribute && node.getAttribute('role')) || '';
              const tag = (node.tagName || '').toLowerCase();
              if (role === 'article' || role === 'listitem' || tag === 'article' || tag === 'li' || tag === 'section') {{
                break;
              }}
            }}
            return best;
          }};

          for (const a of document.querySelectorAll('a[href*="/groups/"]')) {{
            const href = a.href || '';
            if (!href || href.includes('/search/groups')) continue;
            const container = pickContainer(a);
            const contextText = normalize((container && container.textContent) || '').slice(0, {PAGE_LINK_CONTEXT_LIMIT});
            let text = normalize(a.textContent || '');
            if (!text && contextText) {{
              text = contextText.split(/(?:Público|Public) ·/)[0].slice(0, {PAGE_LINK_TEXT_LIMIT});
            }}
            const dedupeKey = `${{href}}|${{text}}|${{contextText.slice(0, 160)}}`;
            if (seen.has(dedupeKey)) continue;
            seen.add(dedupeKey);
            results.push({{
              text: text.slice(0, {PAGE_LINK_TEXT_LIMIT}),
              href,
              context_text: contextText,
            }});
          }}
          return results;
        }}
        """
    )


def normalize_link(link: str) -> str:
    trimmed = html.unescape(str(link or "")).replace("\\/", "/").strip().strip("\"'<>")
    trimmed = trimmed.rstrip(')",.;]}>')
    if trimmed.startswith("http://"):
        return "https://" + trimmed[len("http://") :]
    lower_trimmed = trimmed.lower()
    if lower_trimmed.startswith("chat.whatsapp.com/"):
        return "https://" + trimmed
    if lower_trimmed.startswith("wa.me/"):
        return "https://" + trimmed
    if lower_trimmed.startswith("api.whatsapp.com/"):
        return "https://" + trimmed
    return trimmed


def decode_link_variants(value: str, max_rounds: int = 2) -> list[str]:
    variants: list[str] = []
    current = value
    for _ in range(max_rounds + 1):
        if current and current not in variants:
            variants.append(current)
        decoded = unquote(current)
        if not decoded or decoded == current:
            break
        current = decoded
    return variants


def extract_canonical_group_invite_link(raw_value: str) -> str:
    raw = str(raw_value or "").strip()
    if not raw:
        return ""

    candidates: list[str] = []
    for variant in decode_link_variants(raw, max_rounds=3):
        normalized = normalize_link(variant)
        if normalized and normalized not in candidates:
            candidates.append(normalized)
        unwrapped = unwrap_facebook_redirect(normalized)
        if unwrapped and unwrapped not in candidates:
            candidates.append(unwrapped)

    for candidate in candidates:
        match = WHATSAPP_INVITE_CODE_PATTERN.search(candidate)
        if not match:
            continue
        code = match.group(1)
        return f"https://chat.whatsapp.com/{code}"
    return ""


def canonicalize_link(link: str) -> str:
    normalized = normalize_link(link)
    parsed = urlparse(normalized)
    host = parsed.netloc.lower()

    if "chat.whatsapp.com" in host:
        invite = extract_canonical_group_invite_link(normalized)
        if invite:
            return invite
        return f"https://chat.whatsapp.com{parsed.path.rstrip('/')}"

    if host.endswith("wa.me"):
        return f"https://wa.me{parsed.path.rstrip('/')}"

    if "api.whatsapp.com" in host and parsed.path.startswith("/send"):
        phone = parse_qs(parsed.query).get("phone", [""])[0].strip()
        if phone:
            return f"https://api.whatsapp.com/send?phone={phone}"
        return f"https://api.whatsapp.com{parsed.path.rstrip('/')}"

    return normalized


def candidate_target_key(url: str) -> str:
    normalized = normalize_link(url)
    parsed = urlparse(normalized)
    if "facebook.com" in parsed.netloc.lower() and "/groups/" in parsed.path:
        return extract_facebook_group_key(normalized)
    return canonicalize_link(normalized).lower()


def normalize_identity_text(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip()).lower()


def is_whatsapp_link(link: str) -> bool:
    return is_group_invite_link(link)


def is_group_invite_link(link: str) -> bool:
    return bool(extract_canonical_group_invite_link(link))


def unwrap_facebook_redirect(link: str) -> str:
    normalized = normalize_link(link)
    parsed = urlparse(normalized)
    if parsed.netloc.lower() != "l.facebook.com" or not parsed.path.startswith("/l.php"):
        return normalized

    query = parse_qs(parsed.query)
    target = query.get("u", [""])[0]
    if not target:
        return normalized
    return normalize_link(unquote(target))


def extract_whatsapp_links(raw_text: str) -> set[str]:
    links = set()
    for match in LINK_PATTERN.finditer(raw_text):
        invite = extract_canonical_group_invite_link(match.group(0))
        if invite:
            links.add(invite)

    for match in ENCODED_WHATSAPP_PATTERN.finditer(raw_text):
        invite = extract_canonical_group_invite_link(match.group(0))
        if invite:
            links.add(invite)

    for href in HREF_PATTERN.findall(raw_text):
        invite = extract_canonical_group_invite_link(href)
        if invite:
            links.add(invite)
    return links


def extract_meta_content(html_text: str, property_name: str) -> str:
    patterns = [
        rf'<meta[^>]+property=["\']{re.escape(property_name)}["\'][^>]+content=["\']([^"\']+)["\']',
        rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']{re.escape(property_name)}["\']',
        rf'<meta[^>]+name=["\']{re.escape(property_name)}["\'][^>]+content=["\']([^"\']+)["\']',
        rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']{re.escape(property_name)}["\']',
    ]
    for pattern in patterns:
        match = re.search(pattern, html_text, flags=re.IGNORECASE | re.DOTALL)
        if match:
            return html.unescape(compact_whitespace(match.group(1)))
    return ""


def fast_fetch_whatsapp_invite_metadata(link: str) -> InviteInspection | None:
    canonical_key = canonicalize_link(link).lower()
    request = Request(
        link,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9,pt-BR;q=0.8",
            "Cache-Control": "no-cache",
        },
    )
    try:
        with urlopen(request, timeout=INVITE_FAST_FETCH_TIMEOUT_SEC) as response:
            final_url = canonicalize_link(response.geturl())
            charset = response.headers.get_content_charset() or "utf-8"
            html_text = response.read(250_000).decode(charset, errors="ignore")
    except Exception:
        return None

    og_title = extract_meta_content(html_text, "og:title")
    og_image = extract_meta_content(html_text, "og:image")
    title_match = TITLE_TAG_PATTERN.search(html_text)
    page_title = html.unescape(compact_whitespace(title_match.group(1))) if title_match else ""
    combined = normalize_identity_text(" ".join([og_title, page_title, html_text[:4000], final_url]))

    if any(marker in combined for marker in INVITE_INVALID_MARKERS):
        return InviteInspection(False, canonical_key, "", "", final_url)

    group_name = og_title or page_title
    if is_generic_invite_title(group_name):
        return None
    group_image = og_image.strip()
    if is_default_whatsapp_group_image(group_image):
        group_image = ""

    normalized_title = normalize_identity_text(group_name)
    normalized_image = normalize_identity_text(group_image)
    if normalized_title or normalized_image:
        return InviteInspection(
            True,
            f"group:{normalized_title}|img:{normalized_image}",
            compact_whitespace(group_name),
            group_image,
            final_url,
        )

    return None


def extract_response_text(payload: dict) -> str:
    output_text = payload.get("output_text")
    if isinstance(output_text, str) and output_text.strip():
        return output_text.strip()

    chunks: list[str] = []
    for item in payload.get("output", []):
        for content in item.get("content", []):
            text = content.get("text")
            if isinstance(text, str) and text.strip():
                chunks.append(text.strip())
    return "\n".join(chunks).strip()


def parse_json_response_text(text: str) -> dict:
    cleaned = (text or "").strip()
    candidates = [cleaned]
    if cleaned.startswith("```"):
        fenced = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        fenced = re.sub(r"\s*```$", "", fenced)
        candidates.append(fenced.strip())
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        candidates.append(cleaned[start : end + 1])
    last_error: Exception | None = None
    for candidate in candidates:
        if not candidate:
            continue
        try:
            parsed = json.loads(candidate)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError as exc:
            last_error = exc
    if last_error:
        raise last_error
    raise json.JSONDecodeError("OpenAI response did not contain JSON", cleaned, 0)


def classify_openai_error(exc: Exception) -> str:
    if isinstance(exc, HTTPError):
        if exc.code == 429:
            return "fallback_rate_limited"
        if exc.code in {401, 403}:
            return "fallback_auth_error"
        if 500 <= exc.code <= 599:
            return "fallback_openai_server_error"
    message = compact_whitespace(str(exc)).lower()
    if "too many requests" in message or "rate limit" in message:
        return "fallback_rate_limited"
    if "invalid_api_key" in message or "incorrect api key" in message or "unauthorized" in message:
        return "fallback_auth_error"
    return "fallback_ai_error"


def build_openai_rank_cache_key(candidate: "CandidateRow", goal: str = "", region: str = "") -> str:
    parts = [
        normalize_search_term_key(goal),
        normalize_search_term_key(region),
        normalize_search_term_key(candidate.source),
        normalize_search_term_key(candidate.city),
        normalize_search_term_key(candidate.base_term),
        normalize_search_term_key(candidate.expanded_query),
        normalize_search_term_key(candidate.title),
        normalize_search_term_key(candidate.url),
    ]
    return "|".join(parts)


def parse_card_text(block_text: str) -> tuple[str, str]:
    lines = [compact_whitespace(line) for line in block_text.splitlines()]
    lines = [line for line in lines if line and line != "\u200b"]

    anunciante = ""
    for index, line in enumerate(lines):
        if line in {"See ad details", "See summary details"} and index + 1 < len(lines):
            anunciante = lines[index + 1]
            break

    if not anunciante:
        for line in lines:
            if line.startswith("Library ID:"):
                continue
            if line in {"Sponsored", "Platforms", "EU transparency", "Open Dropdown"}:
                continue
            if re.match(r"^(Active|Inactive)$", line):
                continue
            anunciante = line
            break

    skip_exact = {
        "Platforms",
        "EU transparency",
        "Open Dropdown",
        "Learn more",
        "Visit Instagram profile",
        "Sponsored",
        "Log in",
        "Sorry, we're having trouble playing this video.",
    }
    skip_prefixes = (
        "Library ID:",
        "Started running on",
        "These results include ads",
    )
    body_lines: list[str] = []
    for line in lines:
        if line == anunciante:
            continue
        if line in skip_exact:
            continue
        if line.startswith(skip_prefixes):
            continue
        if re.match(r"^(Active|Inactive)$", line):
            continue
        if re.match(r"^[A-Z0-9.-]+\.[A-Z]{2,}$", line):
            continue
        body_lines.append(line)

    return anunciante, compact_whitespace(" ".join(body_lines))


def call_openai_generate_base_terms(
    goal: str,
    region: str,
    city_strategy: str,
    model: str,
    api_key: str,
    sources: list[str],
    historical_feedback: dict[str, int] | None = None,
    avoid_terms: list[str] | None = None,
    winning_patterns: list[str] | None = None,
    max_terms: int = 12,
) -> list[str]:
    historical_feedback = historical_feedback or {}
    avoid_terms = avoid_terms or []
    winning_patterns = winning_patterns or []
    max_terms = max(1, min(MAX_TERMS_PER_SEARCH, int(max_terms or 12)))
    feedback_lines = "\n".join(
        f"- {cluster}: {total}" for cluster, total in sorted(historical_feedback.items(), key=lambda item: (-item[1], item[0]))
    ) or "Nenhum historico."
    prompt = (
        f"Gere apenas JSON valido com a chave \"base_terms\" contendo uma lista de {max_terms} termos base. "
        "Os termos base nao devem conter cidades. "
        "Voce e o agente responsavel por entender o objetivo do usuario e criar buscas semanticamente boas. "
        "Use o historico apenas quando ele for semanticamente compatível com o objetivo atual; nao copie termos historicos por inercia. "
        "Nao force brasilidade, empregos, moradia, cidade, pais ou qualquer nicho que o objetivo nao peca. "
        "Os termos serao cruzados depois com cidades; nao coloque cidade no termo. "
        "Nao inclua operadores de busca, URLs ou aspas. "
        "Os termos devem servir principalmente para Facebook Groups. "
        "Priorize diversidade semantica real e evite variacoes triviais. "
        "Inclua traducoes/adaptacoes de idioma quando isso aumentar a chance de encontrar grupos, mas mantenha o significado do objetivo. "
        "Retorne apenas JSON.\n\n"
        f"Objetivo: {goal}\n"
        f"Regiao: {region}\n"
        f"Estrategia de cidades: {city_strategy}\n"
        f"Fontes: {', '.join(sources)}\n"
        f"Historico: {feedback_lines}\n"
        f"Padroes vencedores (abstrair, nao copiar): {json.dumps(winning_patterns[:15], ensure_ascii=False)}\n"
        f"Termos/queries para evitar repeticao: {json.dumps(avoid_terms[:30], ensure_ascii=False)}\n"
        "IDIOMA DOS TERMOS: use o idioma principal da cidade/regiao alvo. Para cidades dos EUA sem indicacao de audiencia lusofona no objetivo, gere termos predominantemente em ingles. Para cidades do Brasil, use portugues. Ajuste ao objetivo real do usuario.\n"
    )
    payload = {"model": model, "input": prompt, "max_output_tokens": max(2000, min(8000, 90 * max_terms))}
    if model.startswith("gpt-5"):
        payload["reasoning"] = {"effort": "low"}
    request = Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urlopen(request, timeout=60) as response:
        response_payload = json.loads(response.read().decode("utf-8"))

    text = extract_response_text(response_payload)
    parsed = parse_json_response_text(text)
    raw_terms = parsed.get("base_terms", [])
    if not isinstance(raw_terms, list):
        return []

    terms: list[str] = []
    seen: set[str] = set()
    for item in raw_terms:
        term = compact_whitespace(str(item))
        if not term:
            continue
        lower_term = term.lower()
        if any(token in lower_term for token in ["site:", "http://", "https://", "facebook.com/", "chat.whatsapp.com", "wa.me"]):
            continue
        key = normalize_search_term_key(term)
        if key in seen:
            continue
        seen.add(key)
        terms.append(term)
    return terms[:max_terms]


def score_candidate_rule(
    source: str,
    title: str,
    snippet: str,
    city: str,
    base_term: str,
    expanded_query: str,
    url: str,
) -> tuple[float, str]:
    candidate_context = " ".join([title, snippet, url])
    candidate_haystack = normalize_identity_text(candidate_context)
    haystack = normalize_identity_text(" ".join([title, snippet, city, base_term, expanded_query, url]))
    score = 0.0
    reasons: list[str] = []
    mentioned_cities = detect_known_cities(" ".join([title, snippet, url]))
    mentioned_regions = detect_known_regions(" ".join([title, snippet, url]))
    requested_city_key = normalize_search_term_key(city)
    mentioned_city_keys = {normalize_search_term_key(item) for item in mentioned_cities}
    requested_regions = detect_known_regions(city)
    requested_region_keys = {normalize_search_term_key(item) for item in requested_regions}
    if requested_city_key:
        requested_region_keys.add(requested_city_key)
    mentioned_region_keys = {normalize_search_term_key(item) for item in mentioned_regions}
    city_literal_present = bool(
        city and compact_whitespace(city.lower()) in candidate_haystack
    )
    if "/groups/" in url:
        score += 20
        reasons.append("facebook_group_url")
    query_intent = base_term
    has_query_intent = bool(extract_goal_specific_tokens(query_intent))
    intent_mismatch = has_query_intent and not text_matches_goal(candidate_context, query_intent)
    if not has_query_intent and any(token in candidate_haystack for token in ["brasileir", "brazilian", "brasil"]):
        score += 18
        reasons.append("brazil_signal")
    if intent_mismatch:
        score -= 10
        reasons.append("query_intent_mismatch")
    if any(token in candidate_haystack for token in ["community", "comunidade", "grupo", "grupos", "network", "support"]):
        score += 12
        reasons.append("community_signal")
    if any(token in candidate_haystack for token in ["whatsapp", "wa.me", "chat.whatsapp.com"]):
        score += 18
        reasons.append("whatsapp_signal")
    if not has_query_intent and any(token in candidate_haystack for token in ["emprego", "jobs", "trabalho", "hiring", "work"]):
        score += 10
        reasons.append("jobs_signal")
    if not has_query_intent and any(token in candidate_haystack for token in ["quarto", "aluguel", "rent", "roommate", "housing", "moradia"]):
        score += 10
        reasons.append("housing_signal")
    if not has_query_intent and any(token in candidate_haystack for token in ["classificados", "classified", "venda", "móveis", "moveis", "carros", "services", "servicos"]):
        score += 8
        reasons.append("market_signal")
    if city_literal_present:
        score += 10
        reasons.append("city_literal_match")
    elif city and requested_city_key and requested_city_key in mentioned_city_keys:
        score += 6
        reasons.append("city_match")
    elif city and mentioned_cities:
        score -= 16
        reasons.append("other_city_penalty")
        if source == "facebook_groups":
            score -= 8
            reasons.append("group_city_mismatch")
    if source == "facebook_groups" and city and not city_literal_present and mentioned_region_keys and requested_region_keys and mentioned_region_keys.isdisjoint(requested_region_keys):
        score -= 18
        reasons.append("region_mismatch")
    if source == "google_dorks":
        score -= 4
        reasons.append("google_penalty")
    if len(compact_whitespace(title)) < 4 and len(compact_whitespace(snippet)) < 20:
        score -= 10
        reasons.append("low_context_penalty")
    return score, ",".join(reasons)


def call_openai_rank_candidate(candidate: CandidateRow, api_key: str, model: str, goal: str = "", region: str = "") -> tuple[float, str]:
    target_goal = compact_whitespace(goal) or "links de grupos do WhatsApp relacionados ao termo buscado"
    target_region = compact_whitespace(region) or "regiao informada no job"
    prompt = (
        "Analise este candidato de grupo/pagina e retorne apenas JSON valido com as chaves "
        "\"score\" e \"reason\". "
        "\"score\" deve ser um numero de 0 a 100 indicando o quanto vale abrir este alvo para buscar links de grupos do WhatsApp relacionados ao objetivo informado: 0 irrelevante, 50 incerto, 100 muito promissor. "
        "Nao use objetivos antigos ou historicos se eles nao combinarem com este job. "
        "\"reason\" deve ter no maximo 120 caracteres.\n\n"
        f"Objetivo do job: {target_goal}\n"
        f"Regiao do job: {target_region}\n"
        f"Fonte: {candidate.source}\n"
        f"Cidade: {candidate.city}\n"
        f"Termo base: {candidate.base_term}\n"
        f"Query: {candidate.expanded_query}\n"
        f"Titulo: {candidate.title}\n"
        f"Snippet: {candidate.snippet}\n"
        f"URL: {candidate.url}\n"
    )
    payload = {"model": model, "input": prompt, "max_output_tokens": 800}
    if model.startswith("gpt-5"):
        payload["reasoning"] = {"effort": "low"}
    request = Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urlopen(request, timeout=60) as response:
        response_payload = json.loads(response.read().decode("utf-8"))
    text = extract_response_text(response_payload)
    parsed = parse_json_response_text(text)
    try:
        score = float(parsed.get("score", 0))
    except Exception:
        score = 0.0
    return score, compact_whitespace(str(parsed.get("reason", "")))


def call_openai_generate_supervisor_recommendations(
    metrics: dict,
    recent_reports: list[dict],
    api_key: str,
    model: str,
) -> list[dict]:
    compact_reports = [
        {
            "cycle_id": report.get("cycle_id", ""),
            "decision": report.get("decision", ""),
            "launched_job_id": report.get("launched_job_id", ""),
            "notes": report.get("notes", [])[:3],
        }
        for report in recent_reports[:5]
    ]
    prompt = (
        "Retorne apenas JSON valido com a chave \"items\". "
        "Cada item deve ter: priority, category, hypothesis, recommended_change, acceptance_criteria, prompt_for_codex. "
        "Gere no maximo 4 recomendacoes tecnicas para melhorar um scraper de links de grupos de WhatsApp. "
        "As recomendacoes devem ser acionaveis por outra IA/Codex CLI e focadas em aumentar volume agora, mantendo deduplicacao e validacao final. "
        "Nao proponha proxies ou bypass agressivo. "
        f"Metricas: {json.dumps(metrics, ensure_ascii=False)}\n"
        f"Relatorios recentes: {json.dumps(compact_reports, ensure_ascii=False)}\n"
    )
    payload = {"model": model, "input": prompt}
    request = Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urlopen(request, timeout=60) as response:
        response_payload = json.loads(response.read().decode("utf-8"))
    parsed = parse_json_response_text(extract_response_text(response_payload))
    items = parsed.get("items", [])
    return items if isinstance(items, list) else []


def call_openai_review(record: AdRecord, api_key: str, model: str) -> AIReview:
    prompt = (
        "Analise o anuncio abaixo e responda apenas JSON valido com as chaves "
        '"ai_relevante", "ai_categoria", "ai_resumo". '
        '"ai_relevante" deve ser "sim" ou "nao". '
        '"ai_categoria" deve ser uma entre: '
        '"grupo_brasileiros_eua", "grupo_whatsapp_generico", "nao_relacionado", "incerto". '
        '"ai_resumo" deve ter no maximo 140 caracteres. '
        "Considere especialmente se o anuncio parece divulgar grupo/comunidade de brasileiros nos EUA.\n\n"
        f"Link: {record.link}\n"
        f"Anunciante: {record.anunciante}\n"
        f"Texto: {record.texto_anuncio}\n"
        f"Termo de busca: {record.termo_busca}\n"
    )
    payload = {
        "model": model,
        "input": prompt,
        "max_output_tokens": 800,
    }
    if model.startswith("gpt-5"):
        payload["reasoning"] = {"effort": "low"}
    request = Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urlopen(request, timeout=60) as response:
        response_payload = json.loads(response.read().decode("utf-8"))

    text = extract_response_text(response_payload)
    parsed = parse_json_response_text(text)
    return AIReview(
        link=record.link,
        ai_relevante=str(parsed.get("ai_relevante", "incerto")).strip().lower(),
        ai_categoria=str(parsed.get("ai_categoria", "incerto")).strip(),
        ai_resumo=compact_whitespace(str(parsed.get("ai_resumo", ""))),
    )


def call_openai_generate_terms(
    goal: str,
    region: str,
    sources: list[str],
    city_strategy: str,
    model: str,
    api_key: str,
    cluster_feedback: dict[str, int] | None = None,
    expansion_targets: list[str] | None = None,
    previous_terms: list[str] | None = None,
    term_stats: dict[str, int] | None = None,
    round_index: int = 1,
) -> list[str]:
    previous_terms = previous_terms or []
    term_stats = term_stats or {}
    cluster_feedback = cluster_feedback or {}
    expansion_targets = expansion_targets or []
    feedback_lines = []
    for term, total in sorted(term_stats.items(), key=lambda item: (-item[1], item[0]))[:20]:
        feedback_lines.append(f"- {term}: {total} links")
    feedback_block = "\n".join(feedback_lines) if feedback_lines else "Nenhum teste anterior."
    cluster_feedback_lines = []
    for cluster, total in sorted(cluster_feedback.items(), key=lambda item: (-item[1], item[0])):
        cluster_feedback_lines.append(f"- {cluster}: {total} ocorrencias")
    cluster_feedback_block = "\n".join(cluster_feedback_lines) if cluster_feedback_lines else "Nenhum historico de clusters."
    cluster_plan = [
        "objective_core: termos diretamente ligados ao objetivo do usuario",
        "adjacent_intent: temas vizinhos que preservam o mesmo significado",
        "language_variants: portugues, ingles ou espanhol quando fizer sentido para a regiao",
        "group_discovery: frases naturais que pessoas usariam para achar grupos/comunidades",
        "winning_patterns: generalize o que funcionou sem copiar termos antigos",
    ]
    city_seeds = get_city_seed_list(region, city_strategy)[:30]
    prompt = (
        "Gere apenas JSON valido com a chave \"terms\" contendo uma lista de 12 termos de busca. "
        "Esses termos serao usados em scraping de Facebook Ad Library, Facebook Groups, Facebook Marketplace e Google dorks. "
        "Seu trabalho e agir como pesquisador iterativo: gerar termos, analisar o que funcionou e propor novas exploracoes. "
        "Os termos devem ser realmente uteis, especificos e diferentes entre si. "
        "Misture portugues e ingles apenas quando isso ajudar. "
        "Pense em clusters de busca, nao em frases isoladas. "
        "Cada rodada deve cobrir clusters uteis ao objetivo informado e equilibrar exploracao com aprofundamento. "
        "Nao force brasilidade, empregos, moradia, compra e venda ou qualquer outro nicho se o objetivo do usuario nao pedir isso. "
        "Se houver feedback de rodadas anteriores, aprenda com ele apenas quando for semanticamente compatível com o objetivo atual. "
        "Quando um padrao performar bem, trate isso como inspiracao abstrata, nao como ordem para repetir termos ou cidades. "
        "A prioridade e generalizar o que deu certo para novos alvos semelhantes. "
        "Evite repetir termos ja usados ou variar so uma palavra sem ganho real. "
        "Nunca use operadores de busca como site:, aspas, URLs, barras, ou sintaxe de dork. "
        "Retorne apenas frases normais de busca que possam ser reutilizadas em qualquer fonte. "
        "Cada termo deve caber naturalmente em Facebook Search, Marketplace, Ad Library e Google. "
        "Nao inclua explicacoes, so JSON.\n\n"
        f"Rodada: {round_index}\n"
        f"Regiao alvo: {region}\n"
        f"Estrategia de cidades: {city_strategy}\n"
        f"Fontes alvo: {', '.join(sources)}\n"
        f"Objetivo do usuario: {goal}\n"
        f"Clusters a cobrir: {json.dumps(cluster_plan, ensure_ascii=False)}\n"
        f"Cidades/seeds prioritarias: {json.dumps(city_seeds, ensure_ascii=False)}\n"
        f"Targets de expansao sugeridos: {json.dumps(expansion_targets, ensure_ascii=False)}\n"
        f"Termos ja usados: {json.dumps(previous_terms, ensure_ascii=False)}\n"
        f"Historico de clusters do CSV:\n{cluster_feedback_block}\n"
        f"Resumo de desempenho por termo:\n{feedback_block}\n"
    )
    payload = {
        "model": model,
        "input": prompt,
        "max_output_tokens": 2000,
    }
    if model.startswith("gpt-5"):
        payload["reasoning"] = {"effort": "low"}
    request = Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urlopen(request, timeout=60) as response:
        response_payload = json.loads(response.read().decode("utf-8"))

    text = extract_response_text(response_payload)
    parsed = parse_json_response_text(text)
    raw_terms = parsed.get("terms", [])
    if not isinstance(raw_terms, list):
        return []

    terms: list[str] = []
    seen: set[str] = set()
    for item in raw_terms:
        term = compact_whitespace(str(item))
        if not term:
            continue
        lower_term = term.lower()
        if any(token in lower_term for token in ["site:", "http://", "https://", "facebook.com/", "chat.whatsapp.com", "wa.me"]):
            continue
        key = normalize_search_term_key(term)
        if key in seen:
            continue
        seen.add(key)
        terms.append(term)
    if expansion_targets:
        for target in expansion_targets:
            if len(terms) >= 12:
                break
            candidate = compact_whitespace(target)
            if not candidate:
                continue
            key = normalize_search_term_key(candidate)
            if key in seen:
                continue
            seen.add(key)
            terms.append(candidate)
    return terms[:12]


async def extract_record_from_card(card, term: str, now_iso: str) -> list[AdRecord]:
    html = await card.inner_html()
    links = extract_whatsapp_links(html)
    if not links:
        return []

    text = " ".join(filter(None, [await safe_inner_text(card, selector) for selector in TEXT_SELECTORS]))
    text = compact_whitespace(text)

    anunciante = ""
    for selector in ('h4', 'h3', 'a[role="link"] span', 'strong'):
        anunciante = compact_whitespace(await safe_inner_text(card, selector))
        if anunciante:
            break

    records = []
    for link in links:
        records.append(
            AdRecord(
                link=link,
                anunciante=anunciante,
                texto_anuncio=text,
                data_coleta=now_iso,
                termo_busca=term,
                fonte="ad_library",
            )
        )
    return records


def extract_record_from_block(block: dict[str, str], term: str, now_iso: str) -> list[AdRecord]:
    html = block.get("html", "")
    text = block.get("text", "")
    links = extract_whatsapp_links(f"{html}\n{text}")
    if not links:
        return []

    anunciante, text = parse_card_text(text)
    return [
        AdRecord(
            link=link,
            anunciante=anunciante,
            texto_anuncio=text,
            data_coleta=now_iso,
            termo_busca=term,
            fonte="ad_library",
        )
        for link in links
    ]


def extract_record_from_page_link(item: dict[str, str], term: str, now_iso: str, fonte: str) -> list[AdRecord]:
    href = item.get("href", "")
    text = item.get("text", "")
    context_text = item.get("context_text", "")
    decoded = unwrap_facebook_redirect(href)
    invite_link = extract_canonical_group_invite_link(href)
    if not invite_link:
        invite_link = extract_canonical_group_invite_link(decoded)
    if not invite_link:
        invite_link = extract_canonical_group_invite_link(f"{href}\n{text}\n{context_text}")
    if not invite_link:
        return []

    anunciante, parsed_text = parse_card_text(context_text)
    if not anunciante:
        anunciante = compact_whitespace(text)
    if not parsed_text:
        parsed_text = compact_whitespace(context_text)

    return [
        AdRecord(
            link=invite_link,
            anunciante=anunciante,
            texto_anuncio=parsed_text,
            data_coleta=now_iso,
            termo_busca=term,
            fonte=fonte,
        )
    ]


def extract_google_result_targets(page_links: list[dict[str, str]]) -> list[str]:
    targets: list[str] = []
    seen: set[str] = set()
    for item in page_links:
        href = item.get("href", "")
        parsed = urlparse(href)
        if parsed.netloc.lower() not in {"www.google.com", "google.com"} or parsed.path != "/url":
            continue
        target = parse_qs(parsed.query).get("q", [""])[0]
        if not target:
            continue
        normalized = normalize_link(unquote(target))
        if "facebook.com" not in urlparse(normalized).netloc.lower():
            continue
        if normalized in seen:
            continue
        seen.add(normalized)
        targets.append(normalized)
    return targets


def extract_facebook_group_targets(page_links: list[dict[str, str]]) -> list[str]:
    targets: list[str] = []
    seen: set[str] = set()
    for item in page_links:
        href = normalize_link(item.get("href", ""))
        parsed = urlparse(href)
        if "facebook.com" not in parsed.netloc.lower():
            continue
        if "/groups/" not in parsed.path:
            continue
        if parsed.path.startswith("/search/groups"):
            continue
        cleaned = normalize_facebook_group_candidate_url(f"{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip('/')}/")
        if cleaned in seen:
            continue
        seen.add(cleaned)
        targets.append(cleaned)
    return targets


def build_candidate_row(
    job_id: str,
    query_id: str,
    source: str,
    city: str,
    base_term: str,
    expanded_query: str,
    url: str,
    title: str,
    snippet: str,
) -> CandidateRow:
    score_rule, reason = score_candidate_rule(source, title, snippet, city, base_term, expanded_query, url)
    return CandidateRow(
        job_id=job_id,
        query_id=query_id,
        candidate_id=uuid4().hex,
        source=source,
        city=city,
        base_term=base_term,
        expanded_query=expanded_query,
        url=url,
        title=compact_whitespace(title),
        snippet=compact_whitespace(snippet),
        score_rule=score_rule,
        score_ai=0.0,
        score_total=score_rule,
        decision="pending",
        reason=reason,
        status="discovered",
        records_found=0,
    )


def extract_facebook_group_candidate_rows(
    job_id: str,
    query_row: QueryRow,
    page_links: list[dict[str, str]],
) -> list[CandidateRow]:
    rows: list[CandidateRow] = []
    seen: set[str] = set()
    for item in page_links:
        href = normalize_link(item.get("href", ""))
        parsed = urlparse(href)
        if "facebook.com" not in parsed.netloc.lower():
            continue
        if "/groups/" not in parsed.path or parsed.path.startswith("/search/groups"):
            continue
        cleaned = normalize_facebook_group_candidate_url(f"{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip('/')}/")
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        rows.append(
            build_candidate_row(
                query_row.job_id,
                query_row.query_id,
                "facebook_groups",
                query_row.city,
                query_row.base_term,
                query_row.expanded_query,
                cleaned,
                item.get("text", ""),
                item.get("context_text", ""),
            )
        )
    return rows


def extract_facebook_marketplace_targets(page_links: list[dict[str, str]]) -> list[str]:
    targets: list[str] = []
    seen: set[str] = set()
    for item in page_links:
        href = normalize_link(item.get("href", ""))
        parsed = urlparse(href)
        netloc = parsed.netloc.lower()
        if "facebook.com" not in netloc:
            continue
        if "/marketplace/item/" not in parsed.path:
            continue
        cleaned = f"{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip('/')}/"
        if cleaned in seen:
            continue
        seen.add(cleaned)
        targets.append(cleaned)
    return targets


def extract_facebook_marketplace_candidate_rows(
    job_id: str,
    query_row: QueryRow,
    page_links: list[dict[str, str]],
) -> list[CandidateRow]:
    rows: list[CandidateRow] = []
    seen: set[str] = set()
    for item in page_links:
        href = normalize_link(item.get("href", ""))
        parsed = urlparse(href)
        netloc = parsed.netloc.lower()
        if "facebook.com" not in netloc or "/marketplace/item/" not in parsed.path:
            continue
        cleaned = f"{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip('/')}/"
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        rows.append(
            build_candidate_row(
                query_row.job_id,
                query_row.query_id,
                "facebook_marketplace",
                query_row.city,
                query_row.base_term,
                query_row.expanded_query,
                cleaned,
                item.get("text", ""),
                item.get("context_text", ""),
            )
        )
    return rows


def extract_google_candidate_rows(
    job_id: str,
    query_row: QueryRow,
    page_links: list[dict[str, str]],
) -> list[CandidateRow]:
    rows: list[CandidateRow] = []
    seen: set[str] = set()
    for item in page_links:
        href = item.get("href", "")
        parsed = urlparse(href)
        if parsed.netloc.lower() not in {"www.google.com", "google.com"} or parsed.path != "/url":
            continue
        target = parse_qs(parsed.query).get("q", [""])[0]
        if not target:
            continue
        cleaned = normalize_link(unquote(target))
        if "facebook.com" not in urlparse(cleaned).netloc.lower():
            continue
        cleaned = normalize_facebook_group_candidate_url(cleaned)
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        rows.append(
            build_candidate_row(
                query_row.job_id,
                query_row.query_id,
                "google_dorks",
                query_row.city,
                query_row.base_term,
                query_row.expanded_query,
                cleaned,
                item.get("text", ""),
                item.get("context_text", ""),
            )
        )
    return rows


def extract_bing_candidate_rows(
    job_id: str,
    query_row: QueryRow,
    page_links: list[dict[str, str]],
) -> list[CandidateRow]:
    rows: list[CandidateRow] = []
    seen: set[str] = set()
    for item in page_links:
        href = normalize_link(item.get("href", ""))
        parsed = urlparse(href)
        if "facebook.com" not in parsed.netloc.lower():
            continue
        cleaned = normalize_facebook_group_candidate_url(f"{parsed.scheme}://{parsed.netloc}{parsed.path}")
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        rows.append(
            build_candidate_row(
                query_row.job_id,
                query_row.query_id,
                "google_dorks",
                query_row.city,
                query_row.base_term,
                query_row.expanded_query,
                cleaned,
                item.get("text", ""),
                item.get("context_text", ""),
            )
        )
    return rows


def deduplicate_candidate_rows(rows: list[CandidateRow]) -> list[CandidateRow]:
    unique: dict[str, CandidateRow] = {}
    for row in rows:
        key = candidate_target_key(row.url)
        existing = unique.get(key)
        if existing is None:
            unique[key] = row
            continue
        existing_context = len(compact_whitespace(existing.title)) + len(compact_whitespace(existing.snippet))
        current_context = len(compact_whitespace(row.title)) + len(compact_whitespace(row.snippet))
        if (row.score_rule, current_context) > (existing.score_rule, existing_context):
            unique[key] = row
    return list(unique.values())


async def collect_facebook_group_candidate_rows(
    page: Page,
    query: QueryRow,
    logger: logging.Logger,
    max_candidates: int = FACEBOOK_GROUP_SEARCH_CANDIDATE_LIMIT,
) -> list[CandidateRow]:
    unique: dict[str, CandidateRow] = {}
    stagnant_rounds = 0
    previous_count = -1
    empty_rounds = 0

    for _ in range(FACEBOOK_GROUP_SEARCH_SCROLL_ROUNDS + 1):
        page_links = await collect_facebook_group_search_entries(page)
        rows = extract_facebook_group_candidate_rows(query.job_id, query, page_links)
        for row in rows:
            key = candidate_target_key(row.url)
            existing = unique.get(key)
            if existing is None or (row.score_rule, len(row.snippet)) > (existing.score_rule, len(existing.snippet)):
                unique[key] = row
        current_count = len(unique)
        if current_count >= max_candidates:
            break
        if current_count == 0:
            empty_rounds += 1
            if empty_rounds <= FB_GROUP_SEARCH_EMPTY_RETRIES:
                await page.wait_for_timeout(FB_GROUP_SEARCH_SETTLE_MS)
                await page.mouse.wheel(0, 2200)
                await random_delay(0.05, 0.15)
                continue
        if current_count == previous_count:
            stagnant_rounds += 1
        else:
            stagnant_rounds = 0
            previous_count = current_count
        if stagnant_rounds >= 2:
            break
        await page.mouse.wheel(0, 1800)
        await random_delay(0.05, 0.15)

    rows = list(unique.values())
    rows.sort(key=lambda row: (-row.score_rule, row.url))
    print_progress("facebook_groups_candidates_scan", termo_busca=query.expanded_query, total=len(rows))
    return rows[:max_candidates]


def is_google_block_page(url: str, body_text: str) -> bool:
    lower_url = (url or "").lower()
    lower_body = normalize_identity_text(body_text)
    return (
        "/sorry/" in lower_url
        or "unusual traffic" in lower_body
        or "our systems have detected unusual traffic" in lower_body
        or "this page checks to see if it's really you" in lower_body
    )


async def extract_generic_page_records(
    page: Page,
    term: str,
    fonte: str,
    now_iso: str,
    logger: logging.Logger,
) -> list[AdRecord]:
    results: list[AdRecord] = []
    page_links = await collect_page_links(page)
    found = 0
    for item in page_links:
        try:
            records = extract_record_from_page_link(item, term, now_iso, fonte)
            results.extend(records)
            found += len(records)
        except Exception as exc:
            logger.exception("Erro ao extrair link da pagina para termo '%s' [%s]: %s", term, fonte, exc)
    print_progress("page_link_records", termo_busca=term, fonte=fonte, encontrados=found)
    return results


async def page_has_whatsapp_signal(page: Page) -> bool:
    try:
        return bool(
            await page.evaluate(
                """
                () => {
                  const bodyText = ((document.body && document.body.innerText) || '').toLowerCase();
                  if (
                    bodyText.includes('chat.whatsapp.com') ||
                    bodyText.includes('wa.me/') ||
                    bodyText.includes('api.whatsapp.com') ||
                    bodyText.includes('whatsapp group')
                  ) {
                    return true;
                  }

                  const anchors = Array.from(document.querySelectorAll('a[href]'));
                  for (const a of anchors) {
                    const href = (a.href || '').toLowerCase();
                    if (!href) continue;
                    if (
                      href.includes('chat.whatsapp.com') ||
                      href.includes('wa.me/') ||
                      href.includes('api.whatsapp.com')
                    ) {
                      return true;
                    }
                    if (href.includes('l.facebook.com/l.php')) {
                      try {
                        const target = decodeURIComponent(new URL(a.href).searchParams.get('u') || '').toLowerCase();
                        if (
                          target.includes('chat.whatsapp.com') ||
                          target.includes('wa.me/') ||
                          target.includes('api.whatsapp.com')
                        ) {
                          return true;
                        }
                      } catch (_) {}
                    }
                  }
                  return false;
                }
                """
            )
        )
    except Exception:
        return False


async def collect_whatsapp_page_links(page: Page) -> list[dict[str, str]]:
    return await page.evaluate(
        f"""
        () => {{
          const normalize = (value) => (value || '').replace(/\\s+/g, ' ').trim();
          const isWhatsAppTarget = (hrefValue) => {{
            const href = (hrefValue || '').toLowerCase();
            if (!href) return false;
            if (href.includes('chat.whatsapp.com') || href.includes('wa.me/') || href.includes('api.whatsapp.com')) {{
              return true;
            }}
            if (!href.includes('l.facebook.com/l.php')) return false;
            try {{
              const target = decodeURIComponent(new URL(hrefValue).searchParams.get('u') || '').toLowerCase();
              return target.includes('chat.whatsapp.com') || target.includes('wa.me/') || target.includes('api.whatsapp.com');
            }} catch (_) {{
              return false;
            }}
          }};

          const results = [];
          const seen = new Set();
          for (const a of document.querySelectorAll('a[href]')) {{
            if (!isWhatsAppTarget(a.href || '')) continue;
            const href = a.href || '';
            const text = normalize(a.textContent || '').slice(0, {PAGE_LINK_TEXT_LIMIT});
            const container = a.closest('[role="article"], article, section, li, div[role="main"], div[role="feed"]');
            const contextText = normalize((container && container.textContent) || '').slice(0, {PAGE_LINK_CONTEXT_LIMIT});
            const key = `${{href}}|${{text}}|${{contextText.slice(0, 120)}}`;
            if (seen.has(key)) continue;
            seen.add(key);
            results.push({{
              text,
              href,
              context_text: contextText,
            }});
          }}
          return results;
        }}
        """
    )


async def extract_whatsapp_page_records(
    page: Page,
    term: str,
    fonte: str,
    now_iso: str,
    logger: logging.Logger,
    page_links: list[dict[str, str]] | None = None,
) -> list[AdRecord]:
    results: list[AdRecord] = []
    if page_links is None:
        page_links = await collect_whatsapp_page_links(page)
    found = 0
    for item in page_links:
        try:
            records = extract_record_from_page_link(item, term, now_iso, fonte)
            results.extend(records)
            found += len(records)
        except Exception as exc:
            logger.exception("Erro ao extrair link WhatsApp da pagina para termo '%s' [%s]: %s", term, fonte, exc)
    print_progress("page_link_records_fast", termo_busca=term, fonte=fonte, candidatos=len(page_links), encontrados=found)
    return results


async def extract_page_scan_records(
    page: Page,
    term: str,
    fonte: str,
    now_iso: str,
    logger: logging.Logger,
) -> list[AdRecord]:
    try:
        body_text = compact_whitespace(await page.locator("body").inner_text())
    except Exception as exc:
        logger.exception("Erro ao ler body da pagina para scan '%s' [%s]: %s", term, fonte, exc)
        body_text = ""

    try:
        html_text = await page.content()
    except Exception as exc:
        logger.exception("Erro ao ler HTML da pagina para scan '%s' [%s]: %s", term, fonte, exc)
        html_text = ""

    try:
        page_title = compact_whitespace(await page.title())
    except Exception:
        page_title = ""

    links = extract_whatsapp_links("\n".join([body_text, html_text]))
    if not links:
        print_progress("page_scan_records", termo_busca=term, fonte=fonte, encontrados=0)
        return []

    snippet = compact_whitespace(body_text[:4000])
    records = [
        AdRecord(
            link=link,
            anunciante=page_title,
            texto_anuncio=snippet,
            data_coleta=now_iso,
            termo_busca=term,
            fonte=fonte,
        )
        for link in sorted(links)
    ]
    print_progress("page_scan_records", termo_busca=term, fonte=fonte, encontrados=len(records))
    return records


async def run_facebook_groups_term(
    browser: Browser,
    term: str,
    region: str,
    cookies: list[dict] | None,
    storage_state_path: str | None,
    logger: logging.Logger,
    fast_mode: bool = False,
) -> list[AdRecord]:
    context = await create_context(browser, region, cookies, storage_state_path)
    page = await context.new_page()
    results: list[AdRecord] = []
    now_iso = datetime.now(timezone.utc).isoformat()
    try:
        await retry_goto_simple(page, build_facebook_groups_url(term), logger, "facebook_groups_search")
        await dismiss_dialogs(page)
        search_links = await collect_page_links(page)
        body_text = compact_whitespace(await page.locator("body").inner_text())
        max_groups = 2 if fast_mode else 10
        group_urls = extract_facebook_group_targets(search_links)[:max_groups]
        group_queries = ["chat.whatsapp.com"] if fast_mode else GROUP_SEARCH_TERMS
        print_progress(
            "targets_found",
            fonte="facebook_groups",
            termo_busca=term,
            total=len(group_urls),
            total_links_pagina=len(search_links),
        )
        if not group_urls:
            sample_links = [
                {"text": item.get("text", "")[:120], "href": item.get("href", "")[:200]}
                for item in search_links[:15]
            ]
            print_progress(
                "facebook_groups_debug",
                termo_busca=term,
                url=page.url,
                body_sample=body_text[:1200],
                sample_links=sample_links,
            )

        for group_url in group_urls:
            group_results_before = len(results)
            for group_query in group_queries:
                group_page = await context.new_page()
                try:
                    search_url = build_group_search_url(group_url, group_query)
                    await retry_goto_simple(
                        group_page,
                        search_url,
                        logger,
                        "facebook_group_search",
                        timeout_ms=GROUP_GOTO_TIMEOUT_MS,
                        max_retries=GROUP_GOTO_MAX_RETRIES,
                    )
                    page_links = await collect_whatsapp_page_links(group_page)
                    if not page_links:
                        text_scan_records = await extract_page_scan_records(
                            group_page,
                            f"{term} | group_search:{group_query}",
                            "facebook_groups",
                            now_iso,
                            logger,
                        )
                        if text_scan_records:
                            results.extend(text_scan_records)
                            continue
                        continue
                    extracted = await extract_whatsapp_page_records(
                        group_page,
                        f"{term} | group_search:{group_query}",
                        "facebook_groups",
                        now_iso,
                        logger,
                        page_links=page_links,
                    )
                    if not extracted:
                        text_scan_records = await extract_page_scan_records(
                            group_page,
                            f"{term} | group_search:{group_query}",
                            "facebook_groups",
                            now_iso,
                            logger,
                        )
                        if text_scan_records:
                            results.extend(text_scan_records)
                            continue
                    results.extend(extracted)
                except Exception as exc:
                    logger.exception(
                        "Falha ao buscar '%s' dentro do grupo do Facebook '%s': %s",
                        group_query,
                        group_url,
                        exc,
                    )
                finally:
                    await group_page.close()

            if not fast_mode and len(results) == group_results_before:
                fallback_page = await context.new_page()
                try:
                    await retry_goto_simple(
                        fallback_page,
                        group_url,
                        logger,
                        "facebook_group_page",
                        timeout_ms=GROUP_GOTO_TIMEOUT_MS,
                        max_retries=GROUP_GOTO_MAX_RETRIES,
                    )
                    page_links = await collect_whatsapp_page_links(fallback_page)
                    if not page_links:
                        text_scan_records = await extract_page_scan_records(
                            fallback_page,
                            term,
                            "facebook_groups",
                            now_iso,
                            logger,
                        )
                        if text_scan_records:
                            results.extend(text_scan_records)
                            continue
                        continue
                    extracted = await extract_whatsapp_page_records(
                        fallback_page,
                        term,
                        "facebook_groups",
                        now_iso,
                        logger,
                        page_links=page_links,
                    )
                    if not extracted:
                        text_scan_records = await extract_page_scan_records(
                            fallback_page,
                            term,
                            "facebook_groups",
                            now_iso,
                            logger,
                        )
                        if text_scan_records:
                            results.extend(text_scan_records)
                            continue
                    results.extend(extracted)
                except Exception as exc:
                    logger.exception("Falha ao abrir grupo do Facebook '%s': %s", group_url, exc)
                finally:
                    await fallback_page.close()
        return results
    finally:
        await context.close()


async def run_google_dork_term(
    browser: Browser,
    term: str,
    region: str,
    cookies: list[dict] | None,
    storage_state_path: str | None,
    logger: logging.Logger,
) -> list[AdRecord]:
    context = await create_context(browser, region, cookies, storage_state_path)
    page = await context.new_page()
    results: list[AdRecord] = []
    now_iso = datetime.now(timezone.utc).isoformat()
    try:
        await retry_goto_simple(page, build_google_dork_url(term), logger, "google_dorks_search")
        await random_delay()
        search_links = await collect_page_links(page)
        target_urls = extract_google_result_targets(search_links)[:10]
        print_progress("targets_found", fonte="google_dorks", termo_busca=term, total=len(target_urls))

        for target_url in target_urls:
            target_page = await context.new_page()
            try:
                await retry_goto_simple(target_page, target_url, logger, "google_dorks_target")
                await dismiss_dialogs(target_page)
                await random_delay()
                results.extend(await extract_generic_page_records(target_page, term, "google_dorks", now_iso, logger))
            except Exception as exc:
                logger.exception("Falha ao abrir alvo do Google dork '%s': %s", target_url, exc)
            finally:
                await target_page.close()
        return results
    finally:
        await context.close()


async def run_facebook_marketplace_term(
    browser: Browser,
    term: str,
    region: str,
    cookies: list[dict] | None,
    storage_state_path: str | None,
    logger: logging.Logger,
) -> list[AdRecord]:
    context = await create_context(browser, region, cookies, storage_state_path)
    page = await context.new_page()
    results: list[AdRecord] = []
    now_iso = datetime.now(timezone.utc).isoformat()
    try:
        await retry_goto_simple(page, build_facebook_marketplace_url(term), logger, "facebook_marketplace_search")
        await dismiss_dialogs(page)
        await random_delay()
        search_links = await collect_page_links(page)
        target_urls = extract_facebook_marketplace_targets(search_links)[:10]
        print_progress(
            "targets_found",
            fonte="facebook_marketplace",
            termo_busca=term,
            total=len(target_urls),
            total_links_pagina=len(search_links),
        )

        for target_url in target_urls:
            target_page = await context.new_page()
            try:
                await retry_goto_simple(target_page, target_url, logger, "facebook_marketplace_item")
                await dismiss_dialogs(target_page)
                await random_delay()
                results.extend(
                    await extract_generic_page_records(
                        target_page,
                        term,
                        "facebook_marketplace",
                        now_iso,
                        logger,
                    )
                )
            except Exception as exc:
                logger.exception("Falha ao abrir item do Facebook Marketplace '%s': %s", target_url, exc)
            finally:
                await target_page.close()
        return results
    finally:
        await context.close()


async def safe_inner_text(scope, selector: str) -> str:
    try:
        locator = scope.locator(selector).first
        if await locator.count() == 0:
            return ""
        return await locator.inner_text(timeout=1_500)
    except Exception:
        return ""


def compact_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def is_generic_invite_title(value: str) -> bool:
    normalized = normalize_identity_text(value)
    return normalized in {
        "",
        "whatsapp group invite",
        "group chat invite",
        "convite para grupo do whatsapp",
        "convite para grupo de whatsapp",
        "convite para grupo no whatsapp",
        "invitacion a grupo de whatsapp",
        "invitación a grupo de whatsapp",
        "invitacion al grupo de whatsapp",
        "invitación al grupo de whatsapp",
        "whatsapp",
    }


def is_default_whatsapp_group_image(url: str) -> bool:
    normalized = normalize_identity_text(url)
    return "static.whatsapp.net/rsrc.php" in normalized


def extract_group_name_from_invite_body(body_text: str) -> str:
    lines = [compact_whitespace(line) for line in (body_text or "").splitlines()]
    meaningful = [line for line in lines if line]
    if not meaningful:
        return ""

    normalized_lines = [normalize_identity_text(line) for line in meaningful]
    markers = {"group chat invite", "whatsapp group invite"}
    skip = {
        "skip to content",
        "features",
        "privacy",
        "help center",
        "blog",
        "for business",
        "apps",
        "log in",
        "download",
        "open app",
        "continue to whatsapp web",
        "don't have the app?",
        "download it now",
        "what we do",
        "who we are",
        "need help?",
        "contact us",
        "terms & privacy policy",
        "sitemap",
    }

    for index, normalized in enumerate(normalized_lines):
        if normalized not in markers:
            continue
        for candidate_index in range(index - 1, -1, -1):
            candidate = meaningful[candidate_index]
            candidate_normalized = normalized_lines[candidate_index]
            if not candidate_normalized or candidate_normalized in skip or is_generic_invite_title(candidate):
                continue
            if len(candidate) >= 2:
                return candidate
    return ""


async def scroll_until_limit(page: Page, limit: int, logger: logging.Logger) -> None:
    stagnant_rounds = 0
    previous_count = 0

    while True:
        cards = await collect_cards(page)
        blocks = await collect_card_blocks(page)
        page_links = await collect_page_links(page)
        count = max(len(cards), len(blocks))
        print_progress(
            "scroll_status",
            cards=len(cards),
            blocos=len(blocks),
            links_pagina=len(page_links),
            total_detectado=count,
        )
        if count >= limit:
            logger.info("Limite de cards atingido: %s", count)
            return

        if count == previous_count:
            stagnant_rounds += 1
        else:
            stagnant_rounds = 0
            previous_count = count

        if stagnant_rounds >= 4:
            logger.info("Scroll encerrado sem novos cards apos %s tentativas", stagnant_rounds)
            return

        await page.mouse.wheel(0, random.randint(1800, 2600))
        await random_delay(2.0, 3.0)


async def run_term(
    browser: Browser,
    term: str,
    limit: int,
    region: str,
    cookies: list[dict] | None,
    storage_state_path: str | None,
    logger: logging.Logger,
) -> list[AdRecord]:
    profile = LOCATION_PROFILES[region]
    url = build_url(term, profile["country"])
    context = await create_context(browser, region, cookies, storage_state_path)
    page = await context.new_page()
    results: list[AdRecord] = []

    try:
        await retry_goto(page, url, logger)
        await dismiss_dialogs(page)
        await random_delay()
        await scroll_until_limit(page, limit, logger)

        cards = await collect_cards(page)
        blocks = await collect_card_blocks(page)
        page_links = await collect_page_links(page)
        now_iso = datetime.now(timezone.utc).isoformat()

        if blocks:
            print_progress("extract_mode", termo_busca=term, modo="text_blocks", blocos=len(blocks))
            for index, block in enumerate(blocks[:limit], start=1):
                try:
                    records = extract_record_from_block(block, term, now_iso)
                    results.extend(records)
                except Exception as exc:
                    logger.exception("Erro ao extrair bloco %s para termo '%s': %s", index, term, exc)

                if index % 10 == 0:
                    await random_delay()
        else:
            print_progress("extract_mode", termo_busca=term, modo="page_links_only", cards=len(cards))

        page_link_records = 0
        for item in page_links:
            try:
                records = extract_record_from_page_link(item, term, now_iso, "ad_library")
                results.extend(records)
                page_link_records += len(records)
            except Exception as exc:
                logger.exception("Erro ao extrair link da pagina para termo '%s': %s", term, exc)
        print_progress("page_link_records", termo_busca=term, encontrados=page_link_records)

        return results
    finally:
        await context.close()


def deduplicate(records: Iterable[AdRecord]) -> tuple[list[AdRecord], int]:
    unique: dict[str, AdRecord] = {}
    duplicates = 0
    for record in records:
        key = canonicalize_link(record.link).lower()
        if key in unique:
            duplicates += 1
            continue
        unique[key] = record
    return list(unique.values()), duplicates


def save_csv(records: list[AdRecord], target: Path) -> None:
    with target.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["link", "anunciante", "texto_anuncio", "data_coleta", "termo_busca", "fonte"],
        )
        writer.writeheader()
        for record in records:
            writer.writerow(asdict(record))


def serialize_ad_records_csv(records: list[AdRecord]) -> str:
    output = io.StringIO()
    writer = csv.DictWriter(
        output,
        fieldnames=["link", "anunciante", "texto_anuncio", "data_coleta", "termo_busca", "fonte"],
    )
    writer.writeheader()
    for record in records:
        writer.writerow(asdict(record))
    return output.getvalue()


def append_csv(records: list[AdRecord], target: Path) -> None:
    file_exists = target.exists()
    with target.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["link", "anunciante", "texto_anuncio", "data_coleta", "termo_busca", "fonte"],
        )
        if not file_exists:
            writer.writeheader()
        for record in records:
            writer.writerow(asdict(record))


def sync_snapshot_to_history(snapshot: Path, history: Path) -> None:
    if not snapshot.exists():
        return
    snapshot_rows = list(csv.DictReader(snapshot.open(encoding="utf-8")))
    if not snapshot_rows:
        return

    existing_keys: set[str] = set()
    if history.exists():
        for row in csv.DictReader(history.open(encoding="utf-8")):
            existing_keys.add(canonicalize_link(row.get("link", "")).lower())

    new_rows: list[AdRecord] = []
    for row in snapshot_rows:
        link = canonicalize_link(row.get("link", "")).lower()
        if link in existing_keys:
            continue
        existing_keys.add(link)
        new_rows.append(AdRecord(**row))

    if new_rows:
        append_csv(new_rows, history)


def rebuild_root_snapshot_from_history(history: Path = RESULTS_HISTORY_FILE, target: Path = RESULTS_FILE) -> int:
    rows = load_csv_rows(history)
    records = [AdRecord(**row) for row in rows]
    unique_records, _ = deduplicate(records)
    save_csv(unique_records, target)
    return len(unique_records)


def save_ai_csv(records: list[AdRecord], reviews: dict[str, AIReview], target: Path) -> None:
    with target.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "link",
                "anunciante",
                "texto_anuncio",
                "data_coleta",
                "termo_busca",
                "fonte",
                "ai_relevante",
                "ai_categoria",
                "ai_resumo",
            ],
        )
        writer.writeheader()
        for record in records:
            row = asdict(record)
            review = reviews.get(record.link.lower())
            if review:
                row.update(asdict(review))
            else:
                row.update(
                    {
                        "ai_relevante": "",
                        "ai_categoria": "",
                        "ai_resumo": "",
                    }
                )
            writer.writerow(row)


async def inspect_whatsapp_invite(
    context: BrowserContext,
    link: str,
    logger: logging.Logger,
) -> InviteInspection:
    canonical_key = canonicalize_link(link).lower()
    if not is_whatsapp_link(link):
        return InviteInspection(True, canonical_key, "", "", canonicalize_link(link))

    try:
        fast_result = await asyncio.to_thread(fast_fetch_whatsapp_invite_metadata, link)
        if fast_result is not None:
            return fast_result
    except Exception as exc:
        logger.exception("Falha na validacao HTTP rapida do convite '%s': %s", link, exc)

    page = await context.new_page()
    try:
        await page.goto(link, wait_until="domcontentloaded", timeout=INVITE_PAGE_GOTO_TIMEOUT_MS)
        await page.wait_for_selector("body", timeout=INVITE_PAGE_BODY_TIMEOUT_MS)
        await page.wait_for_timeout(120)

        og_title = ""
        og_image = ""
        try:
            og_title = (await page.locator('meta[property="og:title"]').first.get_attribute("content")) or ""
        except Exception:
            og_title = ""
        try:
            og_image = (await page.locator('meta[property="og:image"]').first.get_attribute("content")) or ""
        except Exception:
            og_image = ""

        body_text = compact_whitespace(await page.locator("body").inner_text())
        derived_name = compact_whitespace(og_title)
        if is_generic_invite_title(derived_name):
            derived_name = extract_group_name_from_invite_body(body_text)
        derived_image = og_image.strip()
        if is_default_whatsapp_group_image(derived_image):
            derived_image = ""

        normalized_title = normalize_identity_text(derived_name)
        normalized_image = normalize_identity_text(derived_image)
        if normalized_title or normalized_image:
            return InviteInspection(
                True,
                f"group:{normalized_title}|img:{normalized_image}",
                derived_name,
                derived_image,
                canonicalize_link(page.url),
            )

        body = body_text.lower()
        title = (await page.title()).strip()
        normalized_title_text = normalize_identity_text(title)
        final_url = page.url.lower()
        combined = " ".join([normalized_title_text, body, final_url])
        if is_group_invite_link(link) and any(marker in combined for marker in INVITE_INVALID_MARKERS):
            return InviteInspection(False, canonical_key, "", "", canonicalize_link(page.url))

        fallback_name = extract_group_name_from_invite_body(body_text)
        if not fallback_name and not is_generic_invite_title(title):
            fallback_name = compact_whitespace(title)
        if fallback_name:
            return InviteInspection(
                True,
                canonical_key,
                fallback_name,
                "",
                canonicalize_link(page.url),
            )
        return InviteInspection(False, canonical_key, "", "", canonicalize_link(page.url))
    except Exception as exc:
        logger.exception("Falha ao validar convite do WhatsApp '%s': %s", link, exc)
        return InviteInspection(False, canonical_key, "", "", canonicalize_link(link))
    finally:
        await page.close()


async def finalize_records(
    browser: Browser,
    region: str,
    records: list[AdRecord],
    logger: logging.Logger,
    stop_check=None,
) -> tuple[list[AdRecord], int, int, dict[str, InviteInspection]]:
    context = await create_context(browser, region)
    kept: list[AdRecord] = []
    seen_identities: set[str] = set()
    inspections: dict[str, InviteInspection] = {}
    removed = 0
    duplicates = 0
    try:
        invite_records: list[AdRecord] = []
        for record in records:
            if not is_group_invite_link(record.link):
                removed += 1
                continue
            invite_records.append(record)

        batch_size = max(1, INVITE_VALIDATION_CONCURRENCY)
        for batch_start in range(0, len(invite_records), batch_size):
            if stop_check:
                stop_check()
            batch = invite_records[batch_start: batch_start + batch_size]
            batch_inspections = await asyncio.gather(
                *[inspect_whatsapp_invite(context, record.link, logger) for record in batch]
            )
            for record, inspection in zip(batch, batch_inspections):
                inspections[canonicalize_link(record.link).lower()] = inspection
                if inspection.valid:
                    if inspection.identity_key in seen_identities:
                        duplicates += 1
                    else:
                        seen_identities.add(inspection.identity_key)
                        kept.append(record)
                else:
                    removed += 1
            verified = min(batch_start + batch_size, len(invite_records))
            if verified % 5 == 0 or verified == len(invite_records):
                print_progress(
                    "invite_validation_progress",
                    verificados=verified,
                    validos=len(kept),
                    expirados=removed,
                    duplicados_grupo=duplicates,
                )
                await random_delay(0.05, 0.12)
        return kept, removed, duplicates, inspections
    finally:
        await context.close()


def configure_logging() -> logging.Logger:
    logger = logging.getLogger("scraper")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    file_handler = logging.FileHandler(ERRORS_FILE, encoding="utf-8")
    file_handler.setLevel(logging.ERROR)
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    )
    logger.addHandler(file_handler)
    return logger


def install_chromium_browser() -> None:
    subprocess.check_call([sys.executable, "-m", "playwright", "install", "chromium"])


async def review_records_with_ai(
    records: list[AdRecord],
    api_key: str,
    model: str,
    logger: logging.Logger,
) -> dict[str, AIReview]:
    reviews: dict[str, AIReview] = {}
    for index, record in enumerate(records, start=1):
        try:
            review = await asyncio.to_thread(call_openai_review, record, api_key, model)
            reviews[record.link.lower()] = review
        except Exception as exc:
            logger.exception("Falha na analise IA do link '%s': %s", record.link, exc)

        if index % 5 == 0:
            await random_delay(0.4, 1.0)
    return reviews


def query_fieldnames() -> list[str]:
    return list(QueryRow.__dataclass_fields__.keys())


def candidate_fieldnames() -> list[str]:
    return list(CandidateRow.__dataclass_fields__.keys())


def raw_record_fieldnames() -> list[str]:
    return [
        "job_id",
        "query_id",
        "candidate_id",
        "link",
        "anunciante",
        "texto_anuncio",
        "data_coleta",
        "termo_busca",
        "fonte",
    ]


def final_record_fieldnames() -> list[str]:
    return [
        "job_id",
        "canonical_link",
        "identity_key",
        "valid",
        "group_name",
        "group_image",
        "final_url",
        "link",
        "anunciante",
        "texto_anuncio",
        "data_coleta",
        "termo_busca",
        "fonte",
    ]


def load_query_rows(path: Path) -> list[QueryRow]:
    rows: list[QueryRow] = []
    for row in load_csv_rows(path):
        rows.append(
            QueryRow(
                job_id=row.get("job_id", ""),
                query_id=row.get("query_id", ""),
                round=int(row.get("round", "1") or 1),
                source=row.get("source", ""),
                city=row.get("city", ""),
                base_term=row.get("base_term", ""),
                expanded_query=row.get("expanded_query", ""),
                status=row.get("status", "planned"),
                candidates_found=int(row.get("candidates_found", "0") or 0),
                records_found=int(row.get("records_found", "0") or 0),
            )
        )
    return rows


def load_candidate_rows(path: Path) -> list[CandidateRow]:
    rows: list[CandidateRow] = []
    for row in load_csv_rows(path):
        rows.append(
            CandidateRow(
                job_id=row.get("job_id", ""),
                query_id=row.get("query_id", ""),
                candidate_id=row.get("candidate_id", ""),
                source=row.get("source", ""),
                city=row.get("city", ""),
                base_term=row.get("base_term", ""),
                expanded_query=row.get("expanded_query", ""),
                url=row.get("url", ""),
                title=row.get("title", ""),
                snippet=row.get("snippet", ""),
                score_rule=float(row.get("score_rule", "0") or 0),
                score_ai=float(row.get("score_ai", "0") or 0),
                score_total=float(row.get("score_total", "0") or 0),
                decision=row.get("decision", "pending"),
                reason=row.get("reason", ""),
                status=row.get("status", "discovered"),
                records_found=int(row.get("records_found", "0") or 0),
            )
        )
    return rows


def load_raw_records(path: Path) -> list[AdRecord]:
    rows = load_csv_rows(path)
    return [
        AdRecord(
            link=row.get("link", ""),
            anunciante=row.get("anunciante", ""),
            texto_anuncio=row.get("texto_anuncio", ""),
            data_coleta=row.get("data_coleta", ""),
            termo_busca=row.get("termo_busca", ""),
            fonte=row.get("fonte", ""),
        )
        for row in rows
    ]


def load_raw_preview_rows(path: Path, job_id: str, limit: int = 20) -> list[dict]:
    if not path.exists() or limit <= 0:
        return []
    rows: list[dict] = []
    seen: set[str] = set()
    with path.open(encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            link = str(row.get("link", "") or "").strip()
            if not link:
                continue
            canonical = canonicalize_link(link)
            identity_key = canonical.lower()
            if identity_key in seen:
                continue
            seen.add(identity_key)
            rows.append(
                {
                    "job_id": job_id,
                    "canonical_link": canonical,
                    "identity_key": identity_key,
                    "valid": "",
                    "group_name": "",
                    "group_image": "",
                    "final_url": canonical,
                    "link": link,
                    "anunciante": row.get("anunciante", ""),
                    "texto_anuncio": row.get("texto_anuncio", ""),
                    "data_coleta": row.get("data_coleta", ""),
                    "termo_busca": row.get("termo_busca", ""),
                    "fonte": row.get("fonte", ""),
                }
            )
            if len(rows) >= limit:
                break
    return rows


async def discover_candidates_for_query(
    browser: Browser,
    query: QueryRow,
    region: str,
    cookies: list[dict] | None,
    storage_state_path: str | None,
    logger: logging.Logger,
) -> list[CandidateRow]:
    if query.source == "ad_library":
        return []

    context = await create_context(browser, region, cookies, storage_state_path)
    page = await context.new_page()
    try:
        if query.source == "facebook_groups":
            await retry_goto_simple(page, build_facebook_groups_url(query.expanded_query), logger, "facebook_groups_search")
            await dismiss_dialogs(page)
            await page.wait_for_timeout(FB_GROUP_SEARCH_SETTLE_MS)
            rows = await collect_facebook_group_candidate_rows(page, query, logger)
            if not rows:
                body_text = compact_whitespace(await page.locator("body").inner_text())
                all_links = await page.evaluate("() => Array.from(document.querySelectorAll('a[href]')).slice(0,30).map(a => a.href)")
                group_links = [h for h in all_links if "/groups/" in h]
                print_progress(
                    "facebook_groups_page_debug",
                    termo_busca=query.expanded_query,
                    final_url=page.url,
                    body_sample=body_text[:600],
                    all_hrefs_sample=all_links[:15],
                    group_hrefs=group_links[:10],
                )
        elif query.source == "facebook_marketplace":
            await retry_goto_simple(page, build_facebook_marketplace_url(query.expanded_query), logger, "facebook_marketplace_search")
            await dismiss_dialogs(page)
            page_links = await collect_page_links(page)
            rows = extract_facebook_marketplace_candidate_rows(query.job_id, query, page_links)
        else:
            await retry_goto_simple(page, build_google_dork_url(query.expanded_query), logger, "google_dorks_search")
            body_text = compact_whitespace(await page.locator("body").inner_text())
            if is_google_block_page(page.url, body_text):
                print_progress(
                    "google_blocked",
                    termo_busca=query.expanded_query,
                    url=page.url,
                    body_sample=body_text[:400],
                )
                await retry_goto_simple(page, build_bing_search_url(query.expanded_query), logger, "bing_fallback_search")
                page_links = await collect_page_links(page)
                rows = extract_bing_candidate_rows(query.job_id, query, page_links)
                print_progress(
                    "google_fallback_bing",
                    termo_busca=query.expanded_query,
                    total=len(rows),
                )
            else:
                page_links = await collect_page_links(page)
                rows = extract_google_candidate_rows(query.job_id, query, page_links)
        print_progress(
            "targets_found",
            fonte=query.source,
            termo_busca=query.expanded_query,
            total=len(rows),
        )
        return rows
    finally:
        await context.close()


async def rank_candidates(
    candidates: list[CandidateRow],
    ai_model: str,
    logger: logging.Logger,
    goal: str = "",
    region: str = "",
) -> list[CandidateRow]:
    global OPENAI_RANK_RATE_LIMITED_UNTIL
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    ranked: list[CandidateRow] = list(candidates)
    for candidate in ranked:
        candidate.score_ai = 0.0
        candidate.score_total = candidate.score_rule

    if api_key and time.time() < OPENAI_RANK_RATE_LIMITED_UNTIL:
        logger.warning(
            "Ranking IA temporariamente pausado por rate limit ate %s",
            datetime.fromtimestamp(OPENAI_RANK_RATE_LIMITED_UNTIL, tz=timezone.utc).isoformat(),
        )
    elif api_key:
        ai_target = sorted(
            [candidate for candidate in ranked if candidate.score_rule >= MIN_AI_RANK_RULE_THRESHOLD],
            key=lambda item: (-item.score_rule, item.url),
        )[:AI_RANK_MAX_CANDIDATES]
        semaphore = asyncio.Semaphore(AI_RANK_CONCURRENCY)

        async def score_with_ai(candidate: CandidateRow) -> None:
            ai_score = 0.0
            ai_reason = ""
            cache_key = build_openai_rank_cache_key(candidate, goal, region)
            cached = OPENAI_RANK_CACHE.get(cache_key)
            if cached is not None:
                ai_score, ai_reason = cached
                bounded_ai_score = max(0.0, min(100.0, ai_score))
                candidate.score_ai = ((bounded_ai_score - 50.0) / 50.0) * MAX_AI_SCORE_BONUS
                candidate.score_total = candidate.score_rule + candidate.score_ai
                candidate.reason = compact_whitespace(",".join(filter(None, [candidate.reason, ai_reason, "ai_cache"])))
                return
            try:
                async with semaphore:
                    ai_score, ai_reason = await asyncio.wait_for(
                        asyncio.to_thread(call_openai_rank_candidate, candidate, api_key, ai_model, goal, region),
                        timeout=8.0,
                    )
            except asyncio.TimeoutError:
                logger.warning("Timeout no ranking IA para candidato '%s'", candidate.url)
            except Exception as exc:
                error_label = classify_openai_error(exc)
                if error_label == "fallback_rate_limited":
                    OPENAI_RANK_RATE_LIMITED_UNTIL = max(
                        OPENAI_RANK_RATE_LIMITED_UNTIL,
                        time.time() + AI_RANK_RATE_LIMIT_BACKOFF_SEC,
                    )
                    logger.warning(
                        "OpenAI em rate limit no ranking IA; pausando novas chamadas por %ss",
                        AI_RANK_RATE_LIMIT_BACKOFF_SEC,
                    )
                else:
                    logger.exception("Falha ao ranquear candidato '%s' com IA: %s", candidate.url, exc)
            else:
                OPENAI_RANK_CACHE[cache_key] = (ai_score, ai_reason)
            bounded_ai_score = max(0.0, min(100.0, ai_score))
            candidate.score_ai = ((bounded_ai_score - 50.0) / 50.0) * MAX_AI_SCORE_BONUS
            candidate.score_total = candidate.score_rule + candidate.score_ai
            candidate.reason = compact_whitespace(",".join(filter(None, [candidate.reason, ai_reason])))
            reason_lower = normalize_identity_text(ai_reason)
            if reason_lower and any(marker in reason_lower for marker in NEGATIVE_AI_REASON_MARKERS):
                candidate.score_total -= 12.0
                candidate.reason = compact_whitespace(",".join(filter(None, [candidate.reason, "ai_negative_reason_penalty"])))

        if ai_target:
            await asyncio.gather(*(score_with_ai(candidate) for candidate in ai_target))

    ranked.sort(key=lambda item: (-item.score_total, -item.score_rule, item.url))
    return ranked


async def collect_from_group_candidate(
    browser: Browser,
    candidate: CandidateRow,
    region: str,
    cookies: list[dict] | None,
    storage_state_path: str | None,
    logger: logging.Logger,
    search_terms: list[str],
    shared_context: BrowserContext | None = None,
    stop_check=None,
    allow_fallback: bool = True,
) -> list[AdRecord]:
    context = shared_context or await create_context(browser, region, cookies, storage_state_path)
    results: list[AdRecord] = []
    now_iso = utc_now_iso()
    effective_search_terms: list[str] = list(search_terms)
    if candidate.score_total >= GROUP_FALLBACK_MIN_SCORE or candidate.score_rule >= GROUP_FALLBACK_MIN_SCORE:
        existing_term_keys = {normalize_search_term_key(item) for item in effective_search_terms}
        for extra_term in GROUP_SECONDARY_SEARCH_TERMS:
            key = normalize_search_term_key(extra_term)
            if key in existing_term_keys:
                continue
            existing_term_keys.add(key)
            effective_search_terms.append(extra_term)
    try:
        for group_query in effective_search_terms:
            if stop_check:
                stop_check()
            page = await context.new_page()
            try:
                await retry_goto_simple(
                    page,
                    build_group_search_url(candidate.url, group_query),
                    logger,
                    "facebook_group_search",
                    timeout_ms=GROUP_GOTO_TIMEOUT_MS,
                    max_retries=GROUP_GOTO_MAX_RETRIES,
                )
                page_links = await collect_whatsapp_page_links(page)
                if not page_links:
                    scan_records: list[AdRecord] = []
                    should_scan_text = candidate.score_total >= GROUP_FALLBACK_MIN_SCORE or candidate.score_rule >= GROUP_FALLBACK_MIN_SCORE
                    if should_scan_text:
                        scan_records = await extract_page_scan_records(
                            page,
                            f"{candidate.expanded_query} | group_search:{group_query}",
                            candidate.source,
                            now_iso,
                            logger,
                        )
                    if scan_records:
                        results.extend(scan_records)
                        break
                    print_progress(
                        "group_quick_skip",
                        fonte=candidate.source,
                        termo_busca=f"{candidate.expanded_query} | group_search:{group_query}",
                        grupo=candidate.url,
                        motivo="no_whatsapp_signal",
                    )
                    continue
                extracted = await extract_whatsapp_page_records(
                    page,
                    f"{candidate.expanded_query} | group_search:{group_query}",
                    candidate.source,
                    now_iso,
                    logger,
                    page_links=page_links,
                )
                if not extracted:
                    scan_records = await extract_page_scan_records(
                        page,
                        f"{candidate.expanded_query} | group_search:{group_query}",
                        candidate.source,
                        now_iso,
                        logger,
                    )
                    if scan_records:
                        results.extend(scan_records)
                        break
                    print_progress(
                        "group_quick_skip",
                        fonte=candidate.source,
                        termo_busca=f"{candidate.expanded_query} | group_search:{group_query}",
                        grupo=candidate.url,
                        motivo="no_extractable_invite",
                    )
                    continue
                results.extend(extracted)
                if results:
                    break
            except Exception as exc:
                logger.exception("Falha ao abrir busca interna do grupo '%s': %s", candidate.url, exc)
            finally:
                await page.close()

        if not results:
            if not allow_fallback:
                print_progress(
                    "group_fallback_skip",
                    fonte=candidate.source,
                    termo_busca=candidate.expanded_query,
                    grupo=candidate.url,
                    motivo="fallback_disabled",
                    score_total=round(candidate.score_total, 2),
                )
                return []
            should_try_fallback = (candidate.score_total >= GROUP_FALLBACK_MIN_SCORE) or (candidate.score_rule >= GROUP_FALLBACK_MIN_SCORE)
            if not should_try_fallback:
                print_progress(
                    "group_fallback_skip",
                    fonte=candidate.source,
                    termo_busca=candidate.expanded_query,
                    grupo=candidate.url,
                    motivo="low_score",
                    score_total=round(candidate.score_total, 2),
                )
                return []
            if stop_check:
                stop_check()
            fallback_page = await context.new_page()
            try:
                await retry_goto_simple(
                    fallback_page,
                    candidate.url,
                    logger,
                    "facebook_group_page",
                    timeout_ms=GROUP_GOTO_TIMEOUT_MS,
                    max_retries=GROUP_GOTO_MAX_RETRIES,
                )
                page_links = await collect_whatsapp_page_links(fallback_page)
                if not page_links:
                    scan_records: list[AdRecord] = []
                    should_scan_text = candidate.score_total >= GROUP_FALLBACK_MIN_SCORE or candidate.score_rule >= GROUP_FALLBACK_MIN_SCORE
                    if should_scan_text:
                        scan_records = await extract_page_scan_records(
                            fallback_page,
                            candidate.expanded_query,
                            candidate.source,
                            now_iso,
                            logger,
                        )
                    if scan_records:
                        results.extend(scan_records)
                        return results
                    print_progress(
                        "group_quick_skip",
                        fonte=candidate.source,
                        termo_busca=candidate.expanded_query,
                        grupo=candidate.url,
                        motivo="no_whatsapp_signal",
                    )
                    return []
                extracted = await extract_whatsapp_page_records(
                    fallback_page,
                    candidate.expanded_query,
                    candidate.source,
                    now_iso,
                    logger,
                    page_links=page_links,
                )
                if not extracted:
                    scan_records = await extract_page_scan_records(
                        fallback_page,
                        candidate.expanded_query,
                        candidate.source,
                        now_iso,
                        logger,
                    )
                    if scan_records:
                        results.extend(scan_records)
                        return results
                    print_progress(
                        "group_quick_skip",
                        fonte=candidate.source,
                        termo_busca=candidate.expanded_query,
                        grupo=candidate.url,
                        motivo="no_extractable_invite",
                    )
                    return []
                results.extend(extracted)
            except Exception as exc:
                logger.exception("Falha ao abrir fallback do grupo '%s': %s", candidate.url, exc)
            finally:
                await fallback_page.close()
        return results
    finally:
        if shared_context is None:
            await context.close()


async def collect_from_candidate(
    browser: Browser,
    candidate: CandidateRow,
    region: str,
    cookies: list[dict] | None,
    storage_state_path: str | None,
    logger: logging.Logger,
    search_terms: list[str],
    shared_context: BrowserContext | None = None,
    stop_check=None,
    allow_group_fallback: bool = True,
) -> list[AdRecord]:
    if candidate.source == "facebook_groups":
        return await collect_from_group_candidate(
            browser,
            candidate,
            region,
            cookies,
            storage_state_path,
            logger,
            search_terms,
            shared_context=shared_context,
            stop_check=stop_check,
            allow_fallback=allow_group_fallback,
        )

    if candidate.source == "google_dorks" and "/groups/" in urlparse(candidate.url).path:
        return await collect_from_group_candidate(
            browser,
            candidate,
            region,
            cookies,
            storage_state_path,
            logger,
            search_terms,
            shared_context=None,
            stop_check=stop_check,
            allow_fallback=allow_group_fallback,
        )

    context = await create_context(browser, region, cookies, storage_state_path)
    page = await context.new_page()
    now_iso = utc_now_iso()
    try:
        if stop_check:
            stop_check()
        target_source = "google_dorks_target" if candidate.source == "google_dorks" else "facebook_marketplace_item"
        await retry_goto_simple(page, candidate.url, logger, target_source)
        await dismiss_dialogs(page)
        scanned_records = await extract_page_scan_records(page, candidate.expanded_query, candidate.source, now_iso, logger)
        if scanned_records:
            unique_records, _ = deduplicate(scanned_records)
            return unique_records
        linked_records = await extract_generic_page_records(page, candidate.expanded_query, candidate.source, now_iso, logger)
        all_records = scanned_records + linked_records
        unique_records, _ = deduplicate(all_records)
        return unique_records
    finally:
        await context.close()


def build_job_final_rows(job_id: str, records: list[AdRecord], inspections: dict[str, InviteInspection]) -> list[dict]:
    rows: list[dict] = []
    for record in records:
        canonical = canonicalize_link(record.link)
        inspection = inspections.get(canonical.lower())
        rows.append(
            {
                "job_id": job_id,
                "canonical_link": canonical,
                "identity_key": inspection.identity_key if inspection else canonical.lower(),
                "valid": "true" if (inspection.valid if inspection else True) else "false",
                "group_name": inspection.group_name if inspection else "",
                "group_image": inspection.group_image if inspection else "",
                "final_url": inspection.final_url if inspection else canonical,
                "link": record.link,
                "anunciante": record.anunciante,
                "texto_anuncio": record.texto_anuncio,
                "data_coleta": record.data_coleta,
                "termo_busca": record.termo_busca,
                "fonte": record.fonte,
            }
        )
    return rows


def build_preview_rows_from_raw(job_id: str, raw_records: list[AdRecord], limit: int | None = 25) -> list[dict]:
    unique_records, _ = deduplicate(raw_records)
    preview_records = unique_records[:limit] if limit else unique_records
    rows: list[dict] = []
    for record in preview_records:
        canonical = canonicalize_link(record.link)
        rows.append(
            {
                "job_id": job_id,
                "canonical_link": canonical,
                "identity_key": canonical.lower(),
                "valid": "",
                "group_name": "",
                "group_image": "",
                "final_url": canonical,
                "link": record.link,
                "anunciante": record.anunciante,
                "texto_anuncio": record.texto_anuncio,
                "data_coleta": record.data_coleta,
                "termo_busca": record.termo_busca,
                "fonte": record.fonte,
            }
        )
    return rows


async def enrich_preview_rows_with_invite_metadata(
    region: str,
    rows: list[dict],
    limit: int = 8,
) -> list[dict]:
    invite_rows = [row for row in rows if is_group_invite_link(str(row.get("link", "")))]
    if not invite_rows:
        return rows

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        context = await create_context(browser, region)
        try:
            for row in invite_rows[:limit]:
                inspection = await inspect_whatsapp_invite(context, str(row.get("link", "")), logging.getLogger("preview"))
                row["valid"] = "true" if inspection.valid else "false"
                row["group_name"] = inspection.group_name or row.get("group_name", "")
                row["group_image"] = inspection.group_image or row.get("group_image", "")
                row["final_url"] = inspection.final_url or row.get("final_url", "")
                row["identity_key"] = inspection.identity_key or row.get("identity_key", "")
            return rows
        finally:
            await context.close()
            await browser.close()


def row_needs_invite_metadata(row: dict) -> bool:
    link = str(row.get("link", ""))
    if not is_group_invite_link(link):
        return False
    if not str(row.get("valid", "")).strip():
        return True
    group_name = str(row.get("group_name", "")).strip()
    group_image = str(row.get("group_image", "")).strip()
    if not group_name:
        return True
    if not group_image:
        return True
    if is_generic_invite_title(group_name):
        return True
    if is_default_whatsapp_group_image(group_image):
        return True
    return False


def merge_invite_inspection_into_row(row: dict, inspection: InviteInspection) -> dict:
    row["valid"] = "true" if inspection.valid else "false"
    row["group_name"] = inspection.group_name or row.get("group_name", "")
    row["group_image"] = inspection.group_image or row.get("group_image", "")
    row["final_url"] = inspection.final_url or row.get("final_url", "")
    row["identity_key"] = inspection.identity_key or row.get("identity_key", "")
    row["canonical_link"] = canonicalize_link(str(row.get("link", "")))
    return row


async def revalidate_final_rows(
    region: str,
    rows: list[dict],
    force: bool = False,
    limit: int | None = None,
) -> tuple[list[dict], int]:
    target_rows = [row for row in rows if is_group_invite_link(str(row.get("link", ""))) and (force or row_needs_invite_metadata(row))]
    if limit is not None:
        target_rows = target_rows[:limit]
    if not target_rows:
        return rows, 0

    updated = 0
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        context = await create_context(browser, region)
        try:
            logger = logging.getLogger("revalidate")
            batch_size = max(1, INVITE_VALIDATION_CONCURRENCY)
            for batch_start in range(0, len(target_rows), batch_size):
                batch = target_rows[batch_start: batch_start + batch_size]
                inspections = await asyncio.gather(
                    *[
                        inspect_whatsapp_invite(context, str(row.get("link", "")), logger)
                        for row in batch
                    ]
                )
                for row, inspection in zip(batch, inspections):
                    before = (
                        str(row.get("valid", "")),
                        str(row.get("group_name", "")),
                        str(row.get("group_image", "")),
                        str(row.get("final_url", "")),
                        str(row.get("identity_key", "")),
                    )
                    merge_invite_inspection_into_row(row, inspection)
                    after = (
                        str(row.get("valid", "")),
                        str(row.get("group_name", "")),
                        str(row.get("group_image", "")),
                        str(row.get("final_url", "")),
                        str(row.get("identity_key", "")),
                    )
                    if after != before:
                        updated += 1
        finally:
            await context.close()
            await browser.close()
    return rows, updated


async def revalidate_job_invite_metadata(job_id: str, force: bool = False) -> dict[str, int]:
    job = load_job(job_id)
    paths = get_job_paths(job_id)
    final_rows = load_csv_rows(paths["final"])
    if not final_rows:
        return {"rows": 0, "updated": 0, "removed_non_group": 0, "removed_invalid": 0, "library_updates": 0}
    filtered_rows = [row for row in final_rows if is_group_invite_link(str(row.get("link", "")))]
    removed_non_group = len(final_rows) - len(filtered_rows)
    updated_rows, updated = await revalidate_final_rows(str(job.get("region", "eua")), filtered_rows, force=force)
    valid_rows = [row for row in updated_rows if str(row.get("valid", "")).lower() == "true"]
    removed_invalid = len(updated_rows) - len(valid_rows)
    write_csv_rows(paths["final"], final_record_fieldnames(), valid_rows)
    library_updates = update_valid_group_library(job_id, valid_rows)
    return {
        "rows": len(valid_rows),
        "updated": updated,
        "removed_non_group": removed_non_group,
        "removed_invalid": removed_invalid,
        "library_updates": library_updates,
    }


async def revalidate_all_jobs_invite_metadata(force: bool = False) -> dict[str, dict[str, int]]:
    results: dict[str, dict[str, int]] = {}
    for job_id in list_job_ids():
        results[job_id] = await revalidate_job_invite_metadata(job_id, force=force)
    return results


def make_stop_check(job_id: str, state: dict[str, bool]):
    def _stop_check() -> None:
        if state.get("requested") or is_job_stop_requested(job_id):
            state["requested"] = True
            raise JobStopRequested(f"Job {job_id} interrompido por solicitacao externa.")
    return _stop_check


def dedupe_terms_preserve_order(terms: list[str], limit: int = 12) -> list[str]:
    deduped: list[str] = []
    seen: set[str] = set()
    for item in terms:
        term = compact_whitespace(str(item))
        key = normalize_search_term_key(term)
        if not term or not key or key in seen:
            continue
        seen.add(key)
        deduped.append(term)
        if len(deduped) >= limit:
            break
    return deduped


def resolve_deferred_ai_terms_for_job(job: dict, paths: dict[str, Path], logger: logging.Logger) -> dict:
    if not bool(job.get("deferred_ai_terms")) or bool(job.get("ai_terms_resolved")):
        return job

    goal = compact_whitespace(str(job.get("goal", "")))
    region = str(job.get("region", "eua"))
    literal_location_goal = bool(job.get("literal_location_goal")) or is_location_like_goal(goal) or is_literal_phrase_goal(goal)
    sources = [str(item) for item in job.get("sources", DEFAULT_SOURCES)]
    requested_term_count = max(1, min(MAX_TERMS_PER_SEARCH, int(job.get("terms_per_city", DEFAULT_TERMS_PER_CITY) or DEFAULT_TERMS_PER_CITY)))
    fallback_terms = dedupe_terms_preserve_order(
        [str(item) for item in job.get("base_terms", [])] + build_goal_base_terms(goal, region, limit=requested_term_count),
        limit=requested_term_count,
    )
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    generated_terms: list[str] = []
    source_label = "fallback_no_api"

    if goal and api_key and not literal_location_goal:
        try:
            history_rows = load_csv_rows(RESULTS_HISTORY_FILE)
            historical_feedback = summarize_cluster_history([AdRecord(**row) for row in history_rows]) if history_rows else {}
            historical_learning = collect_historical_query_learning()
            avoid_terms, winning_patterns = summarize_learning_for_term_generation(historical_learning, limit=40)
            generated_terms = call_openai_generate_base_terms(
                goal,
                region,
                str(job.get("city_strategy", "all")),
                str(job.get("ai_model", "gpt-5-mini")),
                api_key,
                sources,
                historical_feedback,
                avoid_terms=avoid_terms,
                winning_patterns=winning_patterns,
                max_terms=requested_term_count,
            )
            source_label = "openai" if generated_terms else "fallback_empty_ai"
        except Exception as exc:
            logger.exception("Falha ao gerar termos IA em background para job '%s': %s", job.get("job_id"), exc)
            source_label = classify_openai_error(exc)

    resolved_terms = dedupe_terms_preserve_order(generated_terms + fallback_terms, limit=requested_term_count)
    if not resolved_terms:
        resolved_terms = build_default_base_terms(region)

    job["base_terms"] = resolved_terms
    job["deferred_ai_terms"] = False
    job["ai_terms_resolved"] = True
    job["ai_terms_source"] = source_label
    job["literal_location_goal"] = literal_location_goal
    queries = plan_queries_for_job(job)
    save_job(job)
    write_csv_rows(paths["queries"], query_fieldnames(), [asdict(item) for item in queries])
    write_csv_rows(paths["candidates"], candidate_fieldnames(), [])
    write_csv_rows(paths["raw"], raw_record_fieldnames(), [])
    write_csv_rows(paths["final"], final_record_fieldnames(), [])
    append_job_event(
        str(job["job_id"]),
        "ai_terms_resolved",
        source=source_label,
        terms=resolved_terms[:requested_term_count],
        total_queries=len(queries),
    )
    return job


async def persist_job_final_state(
    job: dict,
    raw_records: list[AdRecord],
    browser: Browser,
    logger: logging.Logger,
    stop_check=None,
    status: str = "completed",
    event_name: str = "job_completed",
) -> dict[str, int]:
    paths = get_job_paths(job["job_id"])
    unique_records, _ = deduplicate(raw_records)
    final_records, expired_removed, group_duplicates_removed, inspections = await finalize_records(
        browser,
        job["region"],
        unique_records,
        logger,
        stop_check=stop_check,
    )
    final_rows = build_job_final_rows(job["job_id"], final_records, inspections)
    write_csv_rows(paths["final"], final_record_fieldnames(), final_rows)
    library_updates = update_valid_group_library(job["job_id"], final_rows)
    append_csv(final_records, RESULTS_HISTORY_FILE)
    if job.get("publish_root_snapshot"):
        save_csv(final_records, RESULTS_FILE)
    stats = {
        "raw_total": len(raw_records),
        "unique_total": len(final_records),
        "expired_removed": expired_removed,
        "group_duplicates_removed": group_duplicates_removed,
        "library_updates": library_updates,
    }
    job["status"] = status
    job["finished_at"] = utc_now_iso()
    job["run_pid"] = 0
    job["stop_requested"] = False
    job["stats"] = stats
    save_job(job)
    append_job_event(job["job_id"], event_name, **stats)
    return stats


async def process_query(
    browser: Browser,
    job: dict,
    query: QueryRow,
    logger: logging.Logger,
    stop_check=None,
    runtime_state: dict | None = None,
) -> tuple[QueryRow, list[CandidateRow], list[AdRecord]]:
    if stop_check:
        stop_check()
    if query.source == "ad_library":
        records = await run_term(
            browser,
            query.expanded_query,
            int(job.get("limit", DEFAULT_LIMIT)),
            job["region"],
            None,
            job.get("storage_state_path"),
            logger,
        )
        query.records_found = len(records)
        query.status = "completed"
        return query, [], records

    discovered = await discover_candidates_for_query(
        browser,
        query,
        job["region"],
        None,
        job.get("storage_state_path"),
        logger,
    )
    discovered = deduplicate_candidate_rows(discovered)
    if stop_check:
        stop_check()
    ranked = await rank_candidates(
        discovered,
        str(job.get("ai_model", "gpt-5-mini")),
        logger,
        goal=str(job.get("goal", "")),
        region=str(job.get("region", "")),
    )
    top_k = int(job.get("top_k", {}).get(query.source, DEFAULT_TOP_K.get(query.source, 3)))
    explored_groups = load_explored_groups()
    now_ts = datetime.now(timezone.utc).timestamp()
    kept_candidates: list[CandidateRow] = []
    query_records: list[AdRecord] = []
    reserved_targets = runtime_state.get("reserved_targets") if runtime_state else None
    reservation_lock = runtime_state.get("lock") if runtime_state else None
    for candidate in ranked:
        group_key, cooldown_remaining = get_group_cooldown_status(candidate.url, explored_groups, now_ts=now_ts)
        if cooldown_remaining > 0:
            reused_records: list[AdRecord] = []
            explored_entry = explored_groups.get(group_key, {})
            if int(explored_entry.get("last_records_found", 0) or 0) > 0:
                reused_records = build_reused_records_from_explored_entry(
                    explored_entry,
                    query.expanded_query,
                    candidate.source,
                    goal=str(job.get("goal", "")),
                    limit=REUSED_LIBRARY_RECORD_LIMIT,
                )
                if not reused_records:
                    reused_records = load_reused_records_from_library(
                        query.expanded_query,
                        candidate.source,
                        goal=str(job.get("goal", "")),
                        limit=REUSED_LIBRARY_RECORD_LIMIT,
                    )
            if reused_records:
                candidate.decision = "skip_recently_explored_reuse"
                candidate.status = "reused"
                candidate.records_found = len(reused_records)
                query_records.extend(reused_records)
                candidate.reason = compact_whitespace(
                    ",".join(
                        filter(
                            None,
                            [
                                candidate.reason,
                                f"cooldown:{int(cooldown_remaining)}s",
                                group_key,
                                f"reused_records:{len(reused_records)}",
                            ],
                        )
                    )
                )
            else:
                candidate.decision = "skip_recently_explored"
                candidate.status = "skipped"
                candidate.reason = compact_whitespace(
                    ",".join(
                        filter(
                            None,
                            [
                                candidate.reason,
                                f"cooldown:{int(cooldown_remaining)}s",
                                group_key,
                            ],
                        )
                    )
                )
            continue
        if query.source == "facebook_groups" and candidate.score_total < MIN_GROUP_RULE_SCORE_TO_OPEN:
            candidate.decision = "skip_low_rule_score"
            candidate.status = "skipped"
            candidate.reason = compact_whitespace(
                ",".join(filter(None, [candidate.reason, f"score<{int(MIN_GROUP_RULE_SCORE_TO_OPEN)}"]))
            )
            continue
        if len(kept_candidates) >= top_k:
            candidate.decision = "skip_low_rank"
            candidate.status = "skipped"
            continue
        target_key = candidate_target_key(candidate.url)
        if reservation_lock is not None and reserved_targets is not None:
            async with reservation_lock:
                if target_key in reserved_targets:
                    candidate.decision = "skip_reserved"
                    candidate.status = "skipped"
                    candidate.reason = compact_whitespace(
                        ",".join(filter(None, [candidate.reason, f"reserved:{target_key}"]))
                    )
                    continue
                reserved_targets.add(target_key)
        candidate.decision = "open"
        candidate.status = "ranked"
        kept_candidates.append(candidate)

    search_terms = list(job.get("group_search_terms", GROUP_SEARCH_TERMS))
    shared_context: BrowserContext | None = None
    try:
        if query.source == "facebook_groups" and kept_candidates:
            shared_context = await create_context(browser, job["region"], None, job.get("storage_state_path"))

        for index, candidate in enumerate(kept_candidates):
            if stop_check:
                stop_check()
            records = await collect_from_candidate(
                browser,
                candidate,
                job["region"],
                None,
                job.get("storage_state_path"),
                logger,
                search_terms,
                shared_context,
                stop_check,
                allow_group_fallback=True,
            )
            candidate.records_found = len(records)
            candidate.status = "completed"
            update_explored_group(
                candidate.url,
                len(records),
                job["job_id"],
                candidate.source,
                candidate.expanded_query,
                records=records,
            )
            query_records.extend(records)
            if (
                STOP_AFTER_FIRST_GROUP_HIT
                and query.source == "facebook_groups"
                and len(records) >= MIN_RECORDS_FOR_EARLY_STOP
            ):
                for pending in kept_candidates[index + 1:]:
                    pending.decision = "skip_after_hit"
                    pending.status = "skipped"
                    pending.reason = compact_whitespace(",".join(filter(None, [pending.reason, "early_stop_after_hit"])))
                print_progress(
                    "query_early_stop_after_hit",
                    fonte=query.source,
                    termo_busca=query.expanded_query,
                    encontrados=len(records),
                    candidato=candidate.url,
                )
                break
    finally:
        if shared_context is not None:
            await shared_context.close()

    unique_query_records, _ = deduplicate(query_records)
    query.candidates_found = len(ranked)
    query.records_found = len(unique_query_records)
    query.status = "completed"
    return query, ranked, unique_query_records


async def run_job(job_id: str) -> int:
    ensure_job_dirs()
    paths = get_job_paths(job_id)
    job = load_job(job_id)
    logger = configure_logging()
    job = resolve_deferred_ai_terms_for_job(job, paths, logger)
    queries = load_query_rows(paths["queries"])
    candidates = load_candidate_rows(paths["candidates"])
    raw_records = load_raw_records(paths["raw"])
    stop_state = {"requested": False}
    stop_check = make_stop_check(job_id, stop_state)

    def _signal_stop(signum, _frame) -> None:
        stop_state["requested"] = True
        append_job_event(job_id, "job_signal_received", signal=signum)

    previous_sigterm = signal.getsignal(signal.SIGTERM)
    previous_sigint = signal.getsignal(signal.SIGINT)
    signal.signal(signal.SIGTERM, _signal_stop)
    signal.signal(signal.SIGINT, _signal_stop)

    job["status"] = "running"
    if not job.get("started_at"):
        job["started_at"] = utc_now_iso()
    job["run_pid"] = os.getpid()
    job["stop_requested"] = False
    save_job(job)
    append_job_event(job_id, "job_started", total_queries=len(queries))

    try:
        async with async_playwright() as playwright:
            try:
                browser = await playwright.chromium.launch(headless=bool(job.get("headless", True)))
            except Error:
                install_chromium_browser()
                browser = await playwright.chromium.launch(headless=bool(job.get("headless", True)))
            try:
                pending_queries = interleave_queries_by_source([query for query in queries if query.status != "completed"])
                query_map = {query.query_id: query for query in queries}
                concurrency = max(1, int(job.get("query_concurrency", 3) or 3))
                semaphore = asyncio.Semaphore(concurrency)
                runtime_state = {"lock": asyncio.Lock(), "reserved_targets": set()}

                async def run_with_limit(query: QueryRow):
                    async with semaphore:
                        append_job_event(job_id, "query_started", query_id=query.query_id, query=query.expanded_query, source=query.source)
                        local_query = QueryRow(**asdict(query))
                        local_query.status = "discovering"
                        try:
                            result = await process_query(
                                browser,
                                job,
                                local_query,
                                logger,
                                stop_check=stop_check,
                                runtime_state=runtime_state,
                            )
                            return ("ok", result)
                        except JobStopRequested as exc:
                            local_query.status = "stopped"
                            return ("stopped", (local_query, [], [], str(exc)))
                        except Exception as exc:
                            logger.exception("Falha na query '%s': %s", query.expanded_query, exc)
                            local_query.status = "failed"
                            return ("failed", (local_query, [], [], str(exc)))

                tasks = [asyncio.create_task(run_with_limit(query)) for query in pending_queries]
                for future in asyncio.as_completed(tasks):
                    outcome, payload = await future
                    if outcome == "stopped":
                        result_query, _, _, reason = payload
                        query_map[result_query.query_id] = result_query
                        append_job_event(job_id, "query_stopped", query_id=result_query.query_id, query=result_query.expanded_query, reason=reason)
                        stop_state["requested"] = True
                        for task in tasks:
                            if not task.done():
                                task.cancel()
                        await asyncio.gather(*tasks, return_exceptions=True)
                        break
                    if outcome == "failed":
                        result_query, _, _, reason = payload
                        query_map[result_query.query_id] = result_query
                        write_csv_rows(paths["queries"], query_fieldnames(), [asdict(query_map[item.query_id]) for item in queries])
                        append_job_event(job_id, "query_failed", query_id=result_query.query_id, query=result_query.expanded_query, reason=reason)
                        continue

                    result_query, result_candidates, result_records = payload
                    query_map[result_query.query_id] = result_query
                    candidates.extend(result_candidates)
                    raw_records.extend(result_records)

                    append_csv_rows(paths["candidates"], candidate_fieldnames(), [asdict(item) for item in result_candidates])
                    append_csv_rows(
                        paths["raw"],
                        raw_record_fieldnames(),
                        [
                            {
                                "job_id": job_id,
                                "query_id": result_query.query_id,
                                "candidate_id": "",
                                **asdict(record),
                            }
                            for record in result_records
                        ],
                    )
                    write_csv_rows(paths["queries"], query_fieldnames(), [asdict(query_map[item.query_id]) for item in queries])

                    unique_so_far, duplicates_so_far = deduplicate(raw_records)
                    write_csv_rows(paths["final"], final_record_fieldnames(), build_preview_rows_from_raw(job_id, unique_so_far, limit=None))
                    append_csv(result_records, RESULTS_HISTORY_FILE)
                    append_job_event(
                        job_id,
                        "query_completed",
                        query_id=result_query.query_id,
                        query=result_query.expanded_query,
                        source=result_query.source,
                        candidates_found=result_query.candidates_found,
                        records_found=result_query.records_found,
                    )
                    print_progress(
                        "partial_save",
                        fonte=result_query.source,
                        termo_busca=result_query.expanded_query,
                        rodada=result_query.round,
                        encontrados_termo=result_query.records_found,
                        registros_unicos=len(unique_so_far),
                        duplicatas_removidas=duplicates_so_far,
                    )
                    await random_delay(0.2, 0.8)

                if stop_state["requested"] or is_job_stop_requested(job_id):
                    for query in queries:
                        current = query_map.get(query.query_id, query)
                        if current.status not in {"completed", "failed"}:
                            current.status = "stopped"
                    write_csv_rows(paths["queries"], query_fieldnames(), [asdict(query_map.get(item.query_id, item)) for item in queries])
                    await persist_job_final_state(
                        job,
                        raw_records,
                        browser,
                        logger,
                        stop_check=None,
                        status="stopped",
                        event_name="job_stopped",
                    )
                else:
                    await persist_job_final_state(
                        job,
                        raw_records,
                        browser,
                        logger,
                        stop_check=stop_check,
                        status="completed",
                        event_name="job_completed",
                    )
            finally:
                await browser.close()
    except Exception as exc:
        logger.exception("Falha geral do job '%s': %s", job_id, exc)
        job["status"] = "failed"
        job["finished_at"] = utc_now_iso()
        job["run_pid"] = 0
        job["stop_requested"] = False
        save_job(job)
        append_job_event(job_id, "job_failed", error=str(exc))
        return 1
    finally:
        signal.signal(signal.SIGTERM, previous_sigterm)
        signal.signal(signal.SIGINT, previous_sigint)
    return 0


def create_job(
    goal: str,
    region: str,
    sources: list[str],
    city_strategy: str,
    cities: list[str] | None,
    storage_state_path: str | None,
    ai_model: str,
    headless: bool,
    limit: int,
    rounds: int,
    base_terms: list[str] | None = None,
    max_cities: int = 0,
    query_concurrency: int = DEFAULT_QUERY_CONCURRENCY,
    terms_per_city: int = DEFAULT_TERMS_PER_CITY,
    groups_per_search: int = DEFAULT_GROUPS_PER_SEARCH,
    allow_ai_city_terms: bool = True,
    deferred_ai_terms: bool = False,
) -> dict:
    ensure_job_dirs()
    job_id = make_job_id()
    literal_location_goal = is_location_like_goal(goal) or is_literal_phrase_goal(goal)
    history_rows = load_csv_rows(RESULTS_HISTORY_FILE)
    historical_feedback = summarize_cluster_history([AdRecord(**row) for row in history_rows]) if history_rows else {}
    historical_learning = collect_historical_query_learning()
    avoid_terms, winning_patterns = summarize_learning_for_term_generation(historical_learning, limit=40)
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    requested_term_count = max(1, min(MAX_TERMS_PER_SEARCH, int(terms_per_city or DEFAULT_TERMS_PER_CITY)))
    planned_base_terms = [compact_whitespace(item) for item in (base_terms or []) if compact_whitespace(item)]
    goal_seed_terms = build_goal_base_terms(goal, region, limit=requested_term_count)
    if planned_base_terms:
        planned_base_terms = goal_seed_terms + planned_base_terms
    if not planned_base_terms:
        if goal and api_key and not literal_location_goal:
            try:
                planned_base_terms = call_openai_generate_base_terms(
                    goal,
                    region,
                    city_strategy,
                    ai_model,
                    api_key,
                    sources,
                    historical_feedback,
                    avoid_terms=avoid_terms,
                    winning_patterns=winning_patterns,
                    max_terms=requested_term_count,
                )
            except Exception:
                planned_base_terms = []
        if not planned_base_terms:
            planned_base_terms = goal_seed_terms or build_default_base_terms(region)
        else:
            planned_base_terms = goal_seed_terms + planned_base_terms
    historical_positive_terms = collect_historical_positive_base_terms(limit=8)
    if historical_positive_terms:
        planned_base_terms.extend(
            term
            for term in historical_positive_terms
            if term_matches_goal(term, goal, allow_generic=False)
        )
    deduped_base_terms: list[str] = []
    seen_base_terms: set[str] = set()
    for term in planned_base_terms:
        key = normalize_search_term_key(term)
        if not key or key in seen_base_terms:
            continue
        seen_base_terms.add(key)
        deduped_base_terms.append(term)
    if len(deduped_base_terms) < 10 and not extract_goal_specific_tokens(goal):
        exploratory_terms = expand_base_terms_by_clusters(
            planned_base_terms + build_default_base_terms(region),
            limit=24,
        )
        avoid_term_keys = {normalize_search_term_key(item) for item in avoid_terms if compact_whitespace(item)}
        for term in exploratory_terms:
            key = normalize_search_term_key(term)
            if not key or key in seen_base_terms:
                continue
            if key in avoid_term_keys:
                continue
            seen_base_terms.add(key)
            deduped_base_terms.append(term)
            if len(deduped_base_terms) >= 12:
                break
    planned_base_terms = deduped_base_terms[:] if literal_location_goal else ensure_recall_anchor_terms(
        deduped_base_terms,
        region,
        minimum=MIN_RECALL_ANCHOR_TERMS,
        goal=goal,
    )

    explicit_no_city_search = cities is not None and not any(compact_whitespace(item) for item in cities)
    planned_cities = [""] if explicit_no_city_search else [compact_whitespace(item) for item in (cities or []) if compact_whitespace(item)]
    if not planned_cities:
        adaptive_city_limit = max_cities if max_cities > 0 else DEFAULT_MAX_CITIES
        planned_cities = choose_adaptive_city_list(region, city_strategy, historical_learning, limit=adaptive_city_limit)
    if not planned_cities:
        planned_cities = [""]
    if max_cities > 0 and cities and not explicit_no_city_search:
        planned_cities = planned_cities[:max_cities]

    job = {
        "job_id": job_id,
        "goal": goal,
        "region": region,
        "sources": sources,
        "city_strategy": city_strategy,
        "cities": planned_cities,
        "base_terms": planned_base_terms,
        "rounds": rounds,
        "limit": limit,
        "query_concurrency": max(1, int(query_concurrency)),
        "terms_per_city": max(1, min(MAX_TERMS_PER_SEARCH, int(terms_per_city or DEFAULT_TERMS_PER_CITY))),
        "headless": headless,
        "storage_state_path": storage_state_path or "",
        "ai_model": ai_model,
        "group_search_terms": GROUP_SEARCH_TERMS[:],
        "allow_ai_city_terms": allow_ai_city_terms,
        "literal_location_goal": literal_location_goal,
        "deferred_ai_terms": deferred_ai_terms,
        "ai_terms_resolved": False,
        "ai_terms_source": "",
        "top_k": {**DEFAULT_TOP_K, "facebook_groups": max(1, min(16, int(groups_per_search or DEFAULT_GROUPS_PER_SEARCH)))},
        "publish_root_snapshot": False,
        "status": "created",
        "created_at": utc_now_iso(),
        "started_at": "",
        "finished_at": "",
        "run_pid": 0,
        "stop_requested": False,
        "stop_requested_at": "",
        "stats": {},
    }
    paths = get_job_paths(job_id)
    queries = plan_queries_for_job(job)
    save_job(job)
    write_csv_rows(paths["queries"], query_fieldnames(), [asdict(item) for item in queries])
    write_csv_rows(paths["candidates"], candidate_fieldnames(), [])
    write_csv_rows(paths["raw"], raw_record_fieldnames(), [])
    write_csv_rows(paths["final"], final_record_fieldnames(), [])
    append_job_event(job_id, "job_created", total_queries=len(queries), total_cities=len(planned_cities), total_base_terms=len(planned_base_terms))
    return job


def export_job(job_id: str, target: Path | None = None) -> Path:
    paths = get_job_paths(job_id)
    final_path = paths["final"]
    if not final_path.exists():
        raise FileNotFoundError(f"Arquivo final do job nao encontrado: {job_id}")
    target = target or RESULTS_FILE
    rows = load_csv_rows(final_path)
    exported = [
        AdRecord(
            link=row.get("link", ""),
            anunciante=row.get("anunciante", ""),
            texto_anuncio=row.get("texto_anuncio", ""),
            data_coleta=row.get("data_coleta", ""),
            termo_busca=row.get("termo_busca", ""),
            fonte=row.get("fonte", ""),
        )
        for row in rows
        if row.get("valid", "true") == "true"
    ]
    save_csv(exported, target)
    return target


def spawn_job_runner(job_id: str) -> int:
    paths = get_job_paths(job_id)
    existing_job = load_job(job_id)
    existing_pid = int(existing_job.get("run_pid", 0) or 0)
    if is_pid_running(existing_pid):
        append_job_event(job_id, "job_run_skipped_existing_process", run_pid=existing_pid)
        return existing_pid
    with paths["run_log"].open("ab") as log_handle:
        process = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "job", "run", "--job-id", job_id],
            cwd=str(Path.cwd()),
            stdout=log_handle,
            stderr=log_handle,
            start_new_session=True,
        )
    job = load_job(job_id)
    job["run_pid"] = process.pid
    job["status"] = "running"
    save_job(job)
    append_job_event(job_id, "job_spawned", run_pid=process.pid)
    return process.pid


def create_supervisor_backlog_item(
    category: str,
    priority: str,
    hypothesis: str,
    recommended_change: str,
    acceptance_criteria: str,
    evidence: list[str],
    prompt_for_codex: str,
) -> dict:
    return {
        "id": f"rec-{uuid4().hex[:10]}",
        "created_at": utc_now_iso(),
        "priority": priority,
        "category": category,
        "hypothesis": hypothesis,
        "recommended_change": recommended_change,
        "acceptance_criteria": acceptance_criteria,
        "evidence": evidence,
        "prompt_for_codex": prompt_for_codex,
        "status": "open",
    }


def build_deterministic_supervisor_recommendations(metrics: dict, recent_reports: list[dict]) -> list[dict]:
    recommendations: list[dict] = []
    running_health = metrics.get("running_job_health", [])
    diagnostics_pool = metrics.get("running_job_diagnostics", []) or metrics.get("recent_job_diagnostics", [])
    if metrics.get("top_sources"):
        top_source = metrics["top_sources"][0]["label"]
        recommendations.append(
            create_supervisor_backlog_item(
                "ranking",
                "high",
                f"A fonte {top_source} está liderando o volume e merece mais exploração organizada.",
                f"Aumentar o peso de planejamento para {top_source} e reduzir fontes fracas quando elas passarem 3 ciclos sem ganho.",
                "Um novo ciclo deve priorizar a fonte líder e registrar maior volume bruto sem aumentar bloqueios.",
                [f"Top source atual: {top_source}", f"Métricas: {json.dumps(metrics.get('top_sources', [])[:3], ensure_ascii=False)}"],
                f"Ajuste o planejador do supervisor para priorizar {top_source} quando ela liderar os ciclos recentes, mantendo validação final obrigatória.",
            )
        )
    if metrics.get("top_cities"):
        top_city = metrics["top_cities"][0]["label"]
        recommendations.append(
            create_supervisor_backlog_item(
                "discovery",
                "medium",
                f"A cidade {top_city} concentra muitos achados e pode ser um bom centro para expansão controlada.",
                f"Expandir {top_city} para sub-regiões e combinações de termos vizinhas em novos jobs automáticos.",
                "O supervisor deve lançar pelo menos um job derivado de cidade vizinha quando uma cidade liderar por 2 ciclos.",
                [f"Top city atual: {top_city}"],
                f"Implemente uma heurística de expansão geográfica quando {top_city} ou outra cidade liderar repetidamente os relatórios do supervisor.",
            )
        )
    if not metrics.get("final_total") and metrics.get("history_total", 0) > 0:
        recommendations.append(
            create_supervisor_backlog_item(
                "validation",
                "high",
                "O funil está gerando histórico bruto, mas a consolidação final ainda é baixa.",
                "Revisar a validação final para melhorar detecção de identidade de grupo e descarte de links não-grupo.",
                "Os próximos relatórios devem mostrar melhora na razão validado/bruto.",
                [f"history_total={metrics.get('history_total', 0)}", f"final_total={metrics.get('final_total', 0)}"],
                "Revise a validação final dos convites do WhatsApp para aumentar a taxa de links realmente válidos de grupo.",
            )
        )
    stale_jobs = [item for item in running_health if item.get("stale") or item.get("stuck_finalization")]
    if stale_jobs:
        stale = stale_jobs[0]
        recommendations.append(
            create_supervisor_backlog_item(
                "performance",
                "high",
                f"O job {stale['job_id']} ficou estagnado enquanto ainda bloqueava novos ciclos do supervisor.",
                "Adicionar detecção de estagnação por idade do último evento e permitir que o supervisor ignore ou mate jobs presos na finalização.",
                "Quando um job ficar sem progresso acima do limite, o supervisor deve marcar como estagnado e continuar a exploração.",
                [
                    f"job_id={stale['job_id']}",
                    f"seconds_since_last_event={stale['seconds_since_last_event']}",
                    f"last_event={stale['last_event']}",
                ],
                "Implemente detecção de job estagnado no supervisor e permita lançar novos ciclos mesmo quando houver job preso ou sem progresso.",
            )
        )
    low_yield_jobs = [item for item in running_health if item.get("low_yield")]
    if low_yield_jobs:
        low = low_yield_jobs[0]
        learning = summarize_job_query_learning(str(low["job_id"]))
        recommendations.append(
            create_supervisor_backlog_item(
                "ranking",
                "medium",
                f"O job {low['job_id']} está rodando, mas quase todas as queries retornaram zero.",
                "Fazer o supervisor detectar jobs de baixo rendimento, destacar termos/cidades fracos e substituir execuções saturadas por novas variações.",
                "O relatório do supervisor deve mostrar termos/cidades fracos do job e permitir substituição automática quando o rendimento continuar ruim.",
                [
                    f"job_id={low['job_id']}",
                    f"zero_result_ratio={low['zero_result_ratio']}",
                    f"top_zero_terms={', '.join(learning.get('top_zero_terms', [])[:3])}",
                    f"top_zero_cities={', '.join(learning.get('top_zero_cities', [])[:3])}",
                ],
                "Adicione análise de baixo rendimento por job no supervisor, exponha termos/cidades fracos e permita substituir automaticamente jobs saturados.",
            )
        )
    for diagnostics in diagnostics_pool[:2]:
        for stat in diagnostics.get("source_stats", []):
            source = str(stat.get("source", ""))
            if source == "facebook_groups" and int(stat.get("completed", 0) or 0) >= 5 and int(stat.get("candidates_total", 0) or 0) > 0 and int(stat.get("records_total", 0) or 0) == 0:
                recommendations.append(
                    create_supervisor_backlog_item(
                        "selector_dom",
                        "high",
                        "Facebook Groups está encontrando candidatos, mas não está convertendo esses grupos em links de WhatsApp.",
                        "Revisar a estratégia dentro do grupo: busca interna, ranking dos grupos abertos e extração no conteúdo do grupo.",
                        "O supervisor deve apontar quando há candidatos sem conversão e a próxima rodada precisa testar estratégia ajustada para groups.",
                        [f"job_id={diagnostics['job_id']}", f"candidates_total={stat.get('candidates_total', 0)}", f"records_total={stat.get('records_total', 0)}"],
                        "Adicione diagnóstico e estratégia adaptativa para o caso em que facebook_groups encontra grupos, mas não extrai links.",
                    )
                )
        if diagnostics.get("pattern_counts", {}).get("goto_timeout", 0):
            recommendations.append(
                create_supervisor_backlog_item(
                    "performance",
                    "medium",
                    "Os logs mostram timeouts recorrentes de navegação durante a execução.",
                    "Revisar waits, reduzir caminhos pesados e priorizar fluxos de coleta curtos quando houver timeout recorrente.",
                    "O supervisor deve mostrar timeouts por job e isso deve influenciar a estratégia da rodada seguinte.",
                    [f"job_id={diagnostics['job_id']}", f"goto_timeout={diagnostics['pattern_counts']['goto_timeout']}"],
                    "Inclua análise de timeout por job no supervisor e use isso para ajustar estratégia e complexidade da coleta.",
                )
            )
    recent_blocked = any("google" in normalize_identity_text(" ".join(report.get("notes", []))) and "blocked" in normalize_identity_text(" ".join(report.get("notes", []))) for report in recent_reports[:5])
    if recent_blocked:
        recommendations.append(
            create_supervisor_backlog_item(
                "google_strategy",
                "medium",
                "O Google continua sensível e gera pouco valor relativo neste ambiente.",
                "Reduzir a frequência de queries Google quando houver bloqueio recorrente e usar Google apenas como fonte secundária.",
                "Após 3 ciclos com bloqueio, o supervisor deve diminuir automaticamente a participação de google_dorks nos próximos jobs.",
                ["Bloqueio Google detectado em relatórios recentes."],
                "Implemente um redutor automático de frequência da fonte google_dorks quando o supervisor detectar bloqueio recorrente.",
            )
        )
    return recommendations[:4]


def backlog_merge_key(item: dict) -> tuple[str, str, str]:
    hypothesis = normalize_identity_text(str(item.get("hypothesis", "")))
    if "quase todas as queries retornaram zero" in hypothesis:
        return ("ranking", "low_yield_job", "")
    if "ficou estagnado enquanto ainda bloqueava novos ciclos do supervisor" in hypothesis:
        return ("performance", "stale_running_job", "")
    if "facebook marketplace continua consumindo queries sem produzir links relevantes" in hypothesis:
        return ("discovery", "facebook_marketplace_low_value", "")
    return (
        normalize_identity_text(str(item.get("category", ""))),
        normalize_identity_text(str(item.get("recommended_change", ""))),
        normalize_identity_text(str(item.get("acceptance_criteria", ""))),
    )


def merge_supervisor_backlog(existing: list[dict], new_items: list[dict]) -> list[dict]:
    merged: list[dict] = []
    existing_keys: set[tuple[str, str, str]] = set()
    for item in existing:
        key = backlog_merge_key(item)
        if key in existing_keys:
            continue
        existing_keys.add(key)
        merged.append(item)
    for item in new_items:
        key = backlog_merge_key(item)
        if key in existing_keys:
            continue
        existing_keys.add(key)
        merged.append(item)
    return merged


def build_supervisor_report(cycle_id: str, state: dict, launched_job_id: str, decision: str, notes: list[str], metrics: dict) -> dict:
    return {
        "cycle_id": cycle_id,
        "created_at": utc_now_iso(),
        "status": state.get("status", ""),
        "launched_job_id": launched_job_id,
        "decision": decision,
        "notes": notes,
        "metrics": metrics,
    }


def build_supervisor_summary() -> dict:
    state = load_supervisor_state()
    metrics = build_supervisor_metrics()
    reports = list_supervisor_reports(limit=5)
    backlog = load_supervisor_backlog()
    run_pid = int(state.get("run_pid", 0) or 0)
    runner_alive = is_pid_running(run_pid)
    status = state.get("status", "idle")
    if status in {"running", "stopping"} and not runner_alive:
        status = "stopped" if state.get("stop_requested") else "idle"
        state["status"] = status
        state["run_pid"] = 0
        if status == "stopped" and not state.get("stopped_at"):
            state["stopped_at"] = utc_now_iso()
        save_supervisor_state(state)
    return {
        "status": status,
        "cycle_count": int(state.get("cycle_count", 0) or 0),
        "last_cycle_at": state.get("last_cycle_at", ""),
        "active_job_id": state.get("active_job_id", ""),
        "run_pid": run_pid,
        "runner_alive": runner_alive,
        "metrics": metrics,
        "reports": reports,
        "backlog_open": sum(1 for item in backlog if item.get("status", "open") == "open"),
        "backlog_items": backlog[:8],
        "inspector_answers": build_inspector_answers(metrics),
    }


def choose_next_supervisor_job_config(metrics: dict, learning_feedback: list[dict] | None = None) -> dict:
    metric_labels = [item["label"] for item in metrics.get("top_terms", [])[:12]]
    top_terms = infer_base_terms_from_labels(metric_labels, "eua", limit=8)
    goal = "grupos de brasileiros nos estados unidos"
    sources = ["facebook_groups"]
    cities = get_city_seed_list("eua", "all")
    historical_learning = collect_historical_query_learning()
    if metrics.get("top_sources"):
        ordered_sources = [
            item["label"]
            for item in metrics["top_sources"]
            if item["label"] in DEFAULT_SOURCES and item["label"] != "facebook_marketplace"
        ]
        if ordered_sources:
            sources = ordered_sources + [item for item in sources if item not in ordered_sources]
    term_stats = historical_learning.get("term_stats", {})
    if learning_feedback:
        negative_terms = {
            normalize_identity_text(strip_known_cities_from_text(term))
            for item in learning_feedback
            for term in item.get("top_zero_terms", [])
            if strip_known_cities_from_text(term)
        }
        positive_terms = [
            strip_known_cities_from_text(term)
            for item in learning_feedback
            for term in item.get("top_positive_terms", [])
            if strip_known_cities_from_text(term)
        ]
        negative_cities = {normalize_identity_text(city) for item in learning_feedback for city in item.get("top_zero_cities", []) if city}
        positive_cities = [city for item in learning_feedback for city in item.get("top_positive_cities", []) if city]
        boosted_terms = infer_base_terms_from_labels(positive_terms + top_terms, "eua", limit=8)
        filtered_terms = [term for term in boosted_terms if normalize_identity_text(term) not in negative_terms]
        top_terms = filtered_terms or boosted_terms or top_terms
        if positive_cities:
            preferred_cities: list[str] = []
            seen_cities: set[str] = set()
            for city in positive_cities + [item["label"] for item in metrics.get("top_cities", [])]:
                key = normalize_identity_text(city)
                if not city or key in seen_cities or key in negative_cities:
                    continue
                seen_cities.add(key)
                preferred_cities.append(city)
            for city in cities:
                key = normalize_identity_text(city)
                if key in seen_cities or key in negative_cities:
                    continue
                seen_cities.add(key)
                preferred_cities.append(city)
            cities = preferred_cities
    if not top_terms:
        top_terms = infer_base_terms_from_labels([], "eua", limit=8)
    top_terms = expand_base_terms_by_clusters(metric_labels + top_terms, limit=10) + top_terms
    filtered_top_terms: list[str] = []
    seen_term_keys: set[str] = set()
    for term in top_terms:
        term_key = normalize_search_term_key(term)
        if not term_key or term_key in seen_term_keys:
            continue
        stats = term_stats.get(term_key, {})
        completed = float(stats.get("completed", 0.0) or 0.0)
        records = float(stats.get("records", 0.0) or 0.0)
        zero = float(stats.get("zero", 0.0) or 0.0)
        zero_ratio = (zero / completed) if completed else 0.0
        if is_generic_base_term(term) and filtered_top_terms:
            continue
        if completed >= 8 and records <= 1 and zero_ratio >= 0.75:
            continue
        seen_term_keys.add(term_key)
        filtered_top_terms.append(term)
    top_terms = filtered_top_terms or top_terms
    ranked_cities: list[tuple[float, str]] = []
    city_stats = historical_learning.get("city_stats", {})
    explored_query_stats = historical_learning.get("explored_query_stats", {})
    metric_city_counts = {item["label"]: int(item["count"]) for item in metrics.get("top_cities", [])}
    for city in cities:
        city_key = normalize_search_term_key(city)
        stats = city_stats.get(city_key, {})
        completed = float(stats.get("completed", 0.0) or 0.0)
        records = float(stats.get("records", 0.0) or 0.0)
        zero = float(stats.get("zero", 0.0) or 0.0)
        explored_opens = sum(
            float(value.get("opens", 0.0) or 0.0)
            for query, value in explored_query_stats.items()
            if normalize_identity_text(city) in normalize_identity_text(query)
        )
        explored_hits = sum(
            float(value.get("hits", 0.0) or 0.0)
            for query, value in explored_query_stats.items()
            if normalize_identity_text(city) in normalize_identity_text(query)
        )
        if explored_opens >= 200 and explored_hits >= 5:
            score = -999.0
            ranked_cities.append((score, city))
            continue
        score = records * 6.0
        if completed >= 10 and records == 0:
            score -= 28.0
        if completed >= 6 and records == 0:
            score -= 10.0
        score -= zero * 0.3
        score -= min(explored_opens, 30.0) * 0.9
        if explored_opens >= 24 and explored_hits <= 1:
            score -= 40.0
        if explored_opens >= 80 and explored_hits >= 3:
            score -= 12.0
        score -= min(metric_city_counts.get(city, 0), 120) * 0.08
        if city in [item["label"] for item in metrics.get("top_cities", [])] and metric_city_counts.get(city, 0) < 80:
            score += 2.0
        ranked_cities.append((score, city))
    ranked_cities.sort(key=lambda item: (-item[0], item[1]))
    prioritized_cities = [city for _, city in ranked_cities[:8]]
    diversified_terms: list[str] = []
    seen_terms: set[str] = set()
    for city in prioritized_cities[:6]:
        for term in choose_base_terms_for_city(city, top_terms, historical_learning, limit=2):
            key = normalize_identity_text(term)
            if key in seen_terms:
                continue
            seen_terms.add(key)
            diversified_terms.append(term)
            if len(diversified_terms) >= 5:
                break
        if len(diversified_terms) >= 5:
            break
    if len(diversified_terms) < 5:
        for term in expand_base_terms_by_clusters(metric_labels + diversified_terms + top_terms, limit=12):
            key = normalize_identity_text(term)
            if key in seen_terms or is_generic_base_term(term):
                continue
            seen_terms.add(key)
            diversified_terms.append(term)
            if len(diversified_terms) >= 5:
                break
    if len(diversified_terms) < 5:
        for term in top_terms:
            key = normalize_identity_text(term)
            if key in seen_terms:
                continue
            seen_terms.add(key)
            diversified_terms.append(term)
            if len(diversified_terms) >= 5:
                break
    if diversified_terms:
        top_terms = diversified_terms
    return {
        "goal": goal,
        "region": "eua",
        "sources": [source for source in sources if source != "google_dorks"][:1] or ["facebook_groups"],
        "city_strategy": "all",
        "cities": prioritized_cities or cities[:8],
        "storage_state_path": "facebook_state.json" if Path("facebook_state.json").exists() else "",
        "ai_model": "gpt-5-mini",
        "headless": True,
        "limit": 3,
        "rounds": 1,
        "base_terms": top_terms[:5],
        "max_cities": DEFAULT_MAX_CITIES,
        "query_concurrency": DEFAULT_QUERY_CONCURRENCY,
        "terms_per_city": DEFAULT_TERMS_PER_CITY,
        "groups_per_search": DEFAULT_GROUPS_PER_SEARCH,
    }


def run_supervisor_cycle(ai_model: str = "gpt-5-mini") -> dict:
    ensure_supervisor_dirs()
    state = load_supervisor_state()
    metrics = build_supervisor_metrics()
    cycle_id = f"cycle-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{uuid4().hex[:6]}"
    recent_reports = list_supervisor_reports(limit=5)
    notes: list[str] = []
    launched_job_id = ""
    decision = "observe_only"

    running_jobs = metrics.get("running_job_ids", [])
    running_health = metrics.get("running_job_health", [])
    running_diagnostics = metrics.get("running_job_diagnostics", [])
    recent_diagnostics = metrics.get("recent_job_diagnostics", [])
    learning_feedback: list[dict] = []
    healthy_running_jobs = [item for item in running_health if not item.get("blocked")]
    blocking_running_jobs = [item for item in healthy_running_jobs if not item.get("low_yield")]
    low_yield_running_jobs = [item for item in healthy_running_jobs if item.get("low_yield")]
    blocked_running_jobs = [item for item in running_health if item.get("blocked")]
    if blocked_running_jobs:
        for item in blocked_running_jobs[:3]:
            notes.append(
                f"Job estagnado detectado: {item['job_id']} | ultimo_evento={item['last_event']} | sem_progresso={item['seconds_since_last_event']}s"
            )
    if low_yield_running_jobs:
        for item in low_yield_running_jobs[:3]:
            learning = summarize_job_query_learning(str(item["job_id"]))
            learning_feedback.append(learning)
            notes.append(
                f"Job de baixo rendimento: {item['job_id']} | zero_ratio={item['zero_result_ratio']} | unicos={item['raw_unique_total']}"
            )
            if learning.get("top_zero_terms"):
                notes.append(f"Termos fracos: {', '.join(learning['top_zero_terms'][:3])}")
            if learning.get("top_positive_terms"):
                notes.append(f"Termos que ainda convertem: {', '.join(learning['top_positive_terms'][:2])}")
    diagnostics_pool = running_diagnostics if running_diagnostics else recent_diagnostics
    for diagnostics in diagnostics_pool[:2]:
        for note in diagnostics.get("notes", [])[:4]:
            notes.append(f"Diagnóstico: {note}")
        for rec in diagnostics.get("recommendations", [])[:3]:
            notes.append(f"Estratégia: {rec}")

    replaced_jobs: list[str] = []
    for item in low_yield_running_jobs:
        if not should_replace_low_yield_job(item):
            continue
        if request_stop_job(str(item["job_id"])):
            replaced_jobs.append(str(item["job_id"]))
            notes.append(
                f"Job substituido por baixo rendimento: {item['job_id']} | queries={item['completed_queries']}/{item['total_queries']} | zero_ratio={item['zero_result_ratio']}"
            )

    if replaced_jobs:
        blocking_running_jobs = [item for item in blocking_running_jobs if str(item["job_id"]) not in replaced_jobs]

    diagnosis_signature = build_supervisor_diagnosis_signature(running_health, diagnostics_pool, replaced_jobs)
    repeated_count = count_repeated_supervisor_signature(recent_reports, diagnosis_signature)

    escalated_repeats: list[str] = []
    if repeated_count >= REPEATED_DIAGNOSIS_ESCALATE_CYCLES and low_yield_running_jobs:
        for item in low_yield_running_jobs:
            completed_queries = int(item.get("completed_queries", 0) or 0)
            zero_ratio = float(item.get("zero_result_ratio", 0.0) or 0.0)
            raw_uniques = int(item.get("raw_unique_total", 0) or 0)
            if completed_queries < REPEATED_LOW_YIELD_STOP_MIN_COMPLETED:
                continue
            if zero_ratio < REPEATED_LOW_YIELD_STOP_MIN_ZERO_RATIO:
                continue
            if raw_uniques > REPEATED_LOW_YIELD_STOP_MAX_UNIQUES:
                continue
            job_id = str(item.get("job_id", ""))
            if job_id and request_stop_job(job_id):
                replaced_jobs.append(job_id)
                escalated_repeats.append(job_id)
                notes.append(
                    f"Diagnóstico repetido por {repeated_count + 1} ciclos; job interrompido por estagnação: {job_id}"
                )
        if escalated_repeats:
            blocking_running_jobs = [item for item in blocking_running_jobs if str(item["job_id"]) not in escalated_repeats]
            diagnosis_signature = build_supervisor_diagnosis_signature(running_health, diagnostics_pool, replaced_jobs)

    if blocking_running_jobs and len(blocking_running_jobs) >= int(state.get("max_running_jobs", DEFAULT_SUPERVISOR_MAX_RUNNING_JOBS)):
        state["active_job_id"] = str(blocking_running_jobs[0]["job_id"])
        if repeated_count >= REPEATED_DIAGNOSIS_ESCALATE_CYCLES:
            notes = [
                f"Diagnóstico repetido sem mudança material por {repeated_count + 1} ciclos para {state['active_job_id']}.",
                "O supervisor suprimiu a repetição dos mesmos achados e deixou a recomendação no backlog técnico.",
                f"Job saudável ainda em execução: {', '.join(item['job_id'] for item in blocking_running_jobs[:3])}",
            ]
            decision = "analysis_unchanged"
        else:
            notes.append(f"Há job saudável rodando: {', '.join(item['job_id'] for item in blocking_running_jobs[:3])}")
            decision = "analyzing_running_job"
    elif replaced_jobs:
        state["active_job_id"] = ""
        decision = "stopped_low_yield_job"
        notes = notes[:8]
        if escalated_repeats:
            notes.append("A repetição do mesmo diagnóstico virou ação: o supervisor interrompeu o job e registrou backlog técnico.")
        else:
            notes.append("Jobs de baixo rendimento foram interrompidos; o próximo passo é ajustar estratégia ou código antes de rodar de novo.")
    elif not metrics.get("running_job_ids"):
        job_config = choose_next_supervisor_job_config(metrics, learning_feedback or None)
        new_job = create_job(
            goal=str(job_config["goal"]),
            region=str(job_config["region"]),
            sources=list(job_config["sources"]),
            city_strategy=str(job_config["city_strategy"]),
            cities=list(job_config["cities"]),
            storage_state_path=str(job_config["storage_state_path"]),
            ai_model=str(job_config["ai_model"]),
            headless=bool(job_config["headless"]),
            limit=int(job_config["limit"]),
            rounds=int(job_config["rounds"]),
            base_terms=list(job_config["base_terms"]),
            max_cities=int(job_config["max_cities"]),
            query_concurrency=int(job_config["query_concurrency"]),
            terms_per_city=int(job_config.get("terms_per_city", DEFAULT_TERMS_PER_CITY)),
            groups_per_search=int(job_config.get("groups_per_search", DEFAULT_GROUPS_PER_SEARCH)),
        )
        spawn_job_runner(str(new_job["job_id"]))
        launched_job_id = str(new_job["job_id"])
        state["active_job_id"] = launched_job_id
        decision = "launched_job"
        notes.append(f"Novo job lançado pelo inspetor: {launched_job_id}")
        notes.append(f"Cidades priorizadas: {', '.join(job_config['cities'][:4])}")
        notes.append(f"Termos priorizados: {', '.join(job_config['base_terms'][:4])}")
    elif diagnostics_pool:
        state["active_job_id"] = str(diagnostics_pool[0].get("job_id", ""))
        if repeated_count >= REPEATED_DIAGNOSIS_ESCALATE_CYCLES:
            decision = "analysis_unchanged"
            notes = [
                f"Diagnóstico repetido sem novidade por {repeated_count + 1} ciclos para {state['active_job_id']}.",
                "O supervisor suprimiu o spam e manteve apenas a ação recomendada no backlog técnico.",
            ]
        else:
            decision = "analyze_recent_job"
            notes.append(f"Último job analisado: {state['active_job_id']}")
    else:
        state["active_job_id"] = ""
        decision = "analyze_only"
        notes.append("Nenhum job recente com dados suficientes para análise.")

    deterministic_items = build_deterministic_supervisor_recommendations(metrics, recent_reports)
    backlog_items = load_supervisor_backlog()
    if repeated_count >= REPEATED_DIAGNOSIS_ESCALATE_CYCLES and state.get("active_job_id"):
        deterministic_items.append(
            create_supervisor_backlog_item(
                "supervisor",
                "high",
                f"O supervisor está reencontrando o mesmo diagnóstico para {state['active_job_id']} sem novidade material.",
                "Agregar diagnósticos repetidos por assinatura, parar de repetir logs idênticos e escalar para uma única ação concreta por job.",
                "Quando o mesmo diagnóstico aparecer em 3 ou mais ciclos consecutivos, o painel deve mostrar um resumo compacto e o backlog deve ter uma única recomendação aberta.",
                [
                    f"job_id={state['active_job_id']}",
                    f"repeated_cycles={repeated_count + 1}",
                    f"diagnosis_signature={diagnosis_signature[:240]}",
                ],
                "Implemente supressão de diagnóstico repetido no supervisor, com assinatura por job/fonte e escalada para uma única ação concreta em vez de spam cíclico.",
            )
        )
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    ai_items: list[dict] = []
    if api_key:
        try:
            ai_items = call_openai_generate_supervisor_recommendations(metrics, recent_reports, api_key, ai_model)
        except Exception:
            ai_items = []
    normalized_ai_items = []
    for item in ai_items[:4]:
        if not isinstance(item, dict):
            continue
        normalized_ai_items.append(
            create_supervisor_backlog_item(
                compact_whitespace(str(item.get("category", "ranking"))) or "ranking",
                compact_whitespace(str(item.get("priority", "medium"))) or "medium",
                compact_whitespace(str(item.get("hypothesis", ""))),
                compact_whitespace(str(item.get("recommended_change", ""))),
                compact_whitespace(str(item.get("acceptance_criteria", ""))),
                [f"Gerado pelo supervisor no ciclo {cycle_id}"],
                compact_whitespace(str(item.get("prompt_for_codex", ""))),
            )
        )
    notes = list(dict.fromkeys(note for note in notes if compact_whitespace(note)))[:12]
    merged_backlog = merge_supervisor_backlog(backlog_items, deterministic_items + normalized_ai_items)
    save_supervisor_backlog(merged_backlog)

    report = build_supervisor_report(cycle_id, state, launched_job_id, decision, notes, metrics)
    report["backlog_added"] = len(merged_backlog) - len(backlog_items)
    report["diagnosis_signature"] = diagnosis_signature
    report["repeated_cycle_count"] = repeated_count + 1 if diagnosis_signature else 0
    report_path = save_supervisor_report(cycle_id, report)

    state["last_cycle_at"] = utc_now_iso()
    state["last_report_path"] = str(report_path)
    state["current_cycle_id"] = cycle_id
    state["cycle_count"] = int(state.get("cycle_count", 0) or 0) + 1
    state["last_error"] = ""
    state["last_diagnosis_signature"] = diagnosis_signature
    state["last_diagnosis_repeat_count"] = repeated_count + 1 if diagnosis_signature else 0
    state["last_diagnosis_job_id"] = state.get("active_job_id", "")
    save_supervisor_state(state)
    return report


def request_stop_supervisor() -> bool:
    state = load_supervisor_state()
    state["stop_requested"] = True
    state["status"] = "stopping"
    save_supervisor_state(state)
    append_supervisor_log("supervisor_stop_requested", run_pid=state.get("run_pid", 0))
    pid = int(state.get("run_pid", 0) or 0)
    if is_pid_running(pid):
        try:
            os.kill(pid, signal.SIGTERM)
            time.sleep(1.5)
            if is_pid_running(pid):
                os.kill(pid, signal.SIGKILL)
            state = load_supervisor_state()
            state["status"] = "stopped"
            state["stopped_at"] = utc_now_iso()
            state["run_pid"] = 0
            save_supervisor_state(state)
            return True
        except OSError:
            return False
    state["status"] = "stopped"
    state["stopped_at"] = utc_now_iso()
    state["run_pid"] = 0
    save_supervisor_state(state)
    return True


def run_supervisor_loop(interval_seconds: int = DEFAULT_SUPERVISOR_INTERVAL, ai_model: str = "gpt-5-mini") -> int:
    state = load_supervisor_state()
    state["status"] = "running"
    if not state.get("started_at"):
        state["started_at"] = utc_now_iso()
    state["run_pid"] = os.getpid()
    state["stop_requested"] = False
    state["interval_seconds"] = max(10, int(interval_seconds))
    state["last_error"] = ""
    save_supervisor_state(state)
    append_supervisor_log("supervisor_started", run_pid=os.getpid(), interval_seconds=state["interval_seconds"])
    try:
        while True:
            state = load_supervisor_state()
            if state.get("stop_requested"):
                state["status"] = "stopped"
                state["stopped_at"] = utc_now_iso()
                state["run_pid"] = 0
                save_supervisor_state(state)
                append_supervisor_log("supervisor_stopped", reason="stop_requested")
                return 0
            try:
                report = run_supervisor_cycle(ai_model=ai_model)
                append_supervisor_log(
                    "supervisor_cycle",
                    cycle_id=report["cycle_id"],
                    decision=report["decision"],
                    launched_job_id=report.get("launched_job_id", ""),
                    notes=report.get("notes", []),
                )
                print(json.dumps({"event": "supervisor_cycle", "cycle_id": report["cycle_id"], "decision": report["decision"], "launched_job_id": report.get("launched_job_id", "")}, ensure_ascii=False), flush=True)
            except Exception as exc:
                state = load_supervisor_state()
                state["last_error"] = str(exc)
                state["status"] = "running"
                save_supervisor_state(state)
                append_supervisor_log("supervisor_cycle_failed", error=str(exc))
                print(json.dumps({"event": "supervisor_cycle_failed", "error": str(exc)}, ensure_ascii=False), flush=True)
            time.sleep(max(10, int(state.get("interval_seconds", interval_seconds) or interval_seconds)))
    finally:
        state = load_supervisor_state()
        state["run_pid"] = 0
        if state.get("status") != "stopped":
            state["status"] = "idle"
        save_supervisor_state(state)
        append_supervisor_log("supervisor_exited", status=state.get("status", ""))


def run_async_entrypoint(coro) -> int:
    return asyncio.run(coro)


class JobDashboardHandler(BaseHTTPRequestHandler):
    server_version = "ScraperPanel/1.0"

    def _render_page(self, title: str, body: str, auto_refresh_seconds: int = 0) -> str:
        refresh = (
            f"<meta http-equiv='refresh' content='{auto_refresh_seconds}'>"
            if auto_refresh_seconds > 0
            else ""
        )
        return (
            "<html><head>"
            f"<title>{html.escape(title)}</title>"
            "<meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            f"{refresh}"
            "<style>"
            ":root{--bg:#f6f8f7;--panel:#ffffff;--ink:#111c18;--muted:#66756f;--line:#dce5e1;--accent:#0f766e;--accent-2:#f97316;--good:#13734f;--warn:#a16207;--bad:#b42318;--shadow:0 8px 24px rgba(17,24,39,.06)}"
            "*{box-sizing:border-box}body{margin:0;font-family:'Aptos','Segoe UI',sans-serif;background:radial-gradient(circle at top left,#e2f3ef 0,#f6f8f7 360px);color:var(--ink)}"
            ".shell{max-width:1180px;margin:0 auto;padding:24px 18px 42px}"
            ".hero{display:grid;grid-template-columns:1.05fr .95fr;align-items:start;gap:22px;margin-bottom:22px}"
            ".hero h1{font-size:44px;letter-spacing:-.04em;line-height:.98;margin:0 0 10px}"
            ".hero p{margin:0;color:var(--muted);font-size:16px;max-width:680px}"
            ".grid{display:grid;gap:18px}.grid-4{grid-template-columns:repeat(4,minmax(0,1fr))}.grid-3{grid-template-columns:repeat(3,minmax(0,1fr))}.grid-2{grid-template-columns:repeat(2,minmax(0,1fr))}"
            ".card,.search-panel{background:var(--panel);border:1px solid var(--line);border-radius:8px;box-shadow:var(--shadow);padding:18px}"
            ".metric{padding:16px 18px}.metric .label{font-size:12px;letter-spacing:.07em;text-transform:uppercase;color:var(--muted);margin-bottom:9px}.metric .value{font-size:32px;font-weight:760;line-height:1.05}"
            ".section-title{display:flex;justify-content:space-between;align-items:center;gap:12px;margin:24px 0 12px}.section-title h2{margin:0;font-size:24px;letter-spacing:-.02em}"
            ".pill{display:inline-flex;align-items:center;padding:6px 9px;border-radius:6px;font-size:12px;font-weight:760;letter-spacing:.03em;text-transform:uppercase}"
            ".pill.running,.pill.stopping{background:#fff4d6;color:var(--warn)}.pill.completed,.pill.reused{background:#dff3ea;color:var(--good)}.pill.created,.pill.planned{background:#edf2f0;color:#53615d}.pill.failed,.pill.blocked,.pill.stopped{background:#fee4e2;color:var(--bad)}"
            ".toolbar{display:flex;flex-wrap:wrap;gap:10px}.button,.button:visited{display:inline-flex;align-items:center;justify-content:center;background:var(--accent);color:#fff;text-decoration:none;border:none;border-radius:8px;padding:11px 15px;font-weight:760;cursor:pointer}"
            ".button.secondary{background:#eef3f1;color:var(--ink)}.button.warning{background:var(--accent-2)}.button.full{width:100%}"
            "form.inline{display:flex;flex-wrap:wrap;gap:10px;margin:0}"
            ".form-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.form-grid.compact{margin-top:14px}"
            "label{display:block;font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted);margin-bottom:6px}"
            "input,select,textarea{width:100%;border:1px solid var(--line);background:#fff;padding:11px 12px;border-radius:8px;color:var(--ink);font:inherit}"
            "textarea{min-height:96px;resize:vertical}"
            ".table-wrap{overflow:auto;border:1px solid var(--line);border-radius:8px;background:#fff}"
            "table{width:100%;border-collapse:collapse;font-size:14px}th,td{padding:12px 14px;text-align:left;border-bottom:1px solid #e8efec;vertical-align:top}th{font-size:12px;letter-spacing:.05em;text-transform:uppercase;color:var(--muted);background:#f8fbfa;position:sticky;top:0}"
            "tr:last-child td{border-bottom:none}"
            ".job-grid{display:grid;grid-template-columns:1.2fr .8fr;gap:18px}"
            ".kicker{font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:var(--accent);font-weight:760}"
            ".small{font-size:13px;color:var(--muted)}"
            ".mono{font-family:'SFMono-Regular',Consolas,monospace;font-size:12px}"
            ".list{display:grid;gap:10px}.list-item{display:flex;justify-content:space-between;gap:16px;padding:12px 14px;border:1px solid var(--line);border-radius:8px;background:#fff}"
            ".group-list{display:grid;gap:10px}.group-row{display:grid;grid-template-columns:58px 1fr auto;gap:14px;align-items:center;border:1px solid var(--line);border-radius:8px;background:#fff;padding:12px}.group-photo,.group-placeholder{width:58px;height:58px;border-radius:8px;border:1px solid var(--line);object-fit:cover;background:#eef3f1}.group-placeholder{display:flex;align-items:center;justify-content:center;color:var(--muted);font-weight:760}"
            ".logbox{background:#101816;color:#dbe7e3;border-radius:8px;padding:14px;overflow:auto;border:1px solid #24332f;min-height:160px;max-height:420px;font-family:'SFMono-Regular',Consolas,monospace;font-size:12px;line-height:1.45;white-space:pre-wrap}"
            "details.advanced,details.simple{border:1px solid var(--line);border-radius:8px;background:#fff;padding:12px 14px}details.advanced{margin-top:14px}summary{cursor:pointer;color:var(--ink)}"
            ".muted-row{display:flex;justify-content:space-between;gap:14px;color:var(--muted);font-size:13px;margin-top:10px}.hero-actions{display:flex;justify-content:flex-end;margin-bottom:14px}.search-panel h2{margin:0 0 12px;font-size:22px;letter-spacing:-.02em}"
            "@media (max-width:980px){.grid-4,.grid-3,.grid-2,.job-grid,.form-grid,.hero,.group-row{grid-template-columns:1fr}.hero h1{font-size:34px}.hero-actions{justify-content:flex-start}.group-photo,.group-placeholder{width:52px;height:52px}}"
            "</style></head><body><div class='shell'>"
            f"{body}</div></body></html>"
        )

    def _send_html(self, body: str, status: int = 200) -> None:
        payload = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _send_csv(self, filename: str, payload: str) -> None:
        encoded = payload.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _redirect(self, location: str) -> None:
        self.send_response(303)
        self.send_header("Location", location)
        self.end_headers()

    def _status_class(self, status: str) -> str:
        normalized = (status or "").strip().lower()
        if normalized in {"running", "collecting", "discovering"}:
            return "running"
        if normalized in {"stopping"}:
            return "stopping"
        if normalized in {"reused"}:
            return "reused"
        if normalized in {"stopped"}:
            return "stopped"
        if normalized in {"completed"}:
            return "completed"
        if normalized in {"failed", "blocked"}:
            return "failed"
        return "created"

    def _status_label(self, status: str) -> str:
        mapping = {
            "blocked": "bloqueada",
            "completed": "concluida",
            "collecting": "coletando",
            "created": "pronta",
            "discovering": "buscando",
            "failed": "falhou",
            "planned": "planejada",
            "reused": "reaproveitado",
            "running": "rodando",
            "skipped": "pulado",
            "stopped": "parada",
            "stopping": "parando",
        }
        normalized = (status or "").strip().lower()
        return mapping.get(normalized, status or "pendente")

    def _format_datetime(self, value: str) -> str:
        raw = (value or "").strip()
        if not raw:
            return ""
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return parsed.astimezone(timezone.utc).strftime("%d/%m %H:%M UTC")
        except ValueError:
            return raw

    def _parse_cities_input(self, value: str) -> list[str] | None:
        cities: list[str] = []
        seen: set[str] = set()
        for item in re.split(r"[\n;,]+", value or ""):
            city = compact_whitespace(item)
            key = normalize_search_term_key(city)
            if not city or key in seen:
                continue
            seen.add(key)
            cities.append(city)
        return cities or None

    def _find_recent_active_job(self, goal: str, region: str, sources: list[str], window_seconds: int = 600) -> str:
        goal_key = normalize_search_term_key(goal)
        source_key = ",".join(sorted(sources))
        now = datetime.now(timezone.utc)
        for job_id in list_job_ids()[:40]:
            try:
                job = load_job(job_id)
            except FileNotFoundError:
                continue
            if normalize_search_term_key(str(job.get("goal", ""))) != goal_key:
                continue
            if str(job.get("region", "")) != region:
                continue
            if ",".join(sorted(str(item) for item in job.get("sources", []))) != source_key:
                continue
            status = str(job.get("status", "")).lower()
            pid = int(job.get("run_pid", 0) or 0)
            if status == "running" and is_pid_running(pid):
                return job_id
            created_at = parse_iso_datetime(str(job.get("created_at", "")))
            if status in {"created", "planned"} and created_at and (now - created_at).total_seconds() <= window_seconds:
                return job_id
        return ""

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            jobs = [build_job_summary(job_id) for job_id in list_job_ids()]
            supervisor = build_supervisor_summary()
            saved_groups = load_saved_group_rows()
            running_jobs = sum(1 for job in jobs if str(job.get("status")) == "running")
            total_final = sum(int(job.get("final_total", 0) or 0) for job in jobs)
            jobs_table_rows = []
            for job in jobs[:20]:
                status = html.escape(self._status_label(str(job["status"])))
                display_goal = compact_whitespace(str(job.get("goal") or "Busca sem nome"))
                created_label = self._format_datetime(str(job.get("created_at") or ""))
                actions = (
                    f"<form class='inline' method='post' action='/jobs/{html.escape(str(job['job_id']))}/stop'><button class='button secondary' type='submit'>Parar</button></form>"
                    if str(job["status"]) == "running"
                    else f"<form class='inline' method='post' action='/jobs/{html.escape(str(job['job_id']))}/run'><button class='button secondary' type='submit'>Rodar de novo</button></form>"
                )
                jobs_table_rows.append(
                    "<tr>"
                    f"<td><a href=\"/jobs/{html.escape(str(job['job_id']))}\">{html.escape(display_goal)}</a><div class='small'>{html.escape(created_label)} · <span class='mono'>{html.escape(str(job['job_id']))}</span></div></td>"
                    f"<td><span class='pill {self._status_class(str(job['status']))}'>{status}</span></td>"
                    f"<td>{job['queries_completed']}/{job['queries_total']}</td>"
                    f"<td>{job['final_total']}</td>"
                    f"<td><div class='toolbar'><a class='button secondary' href='/jobs/{html.escape(str(job['job_id']))}'>Abrir</a>{actions}</div></td>"
                    "</tr>"
                )
            body = self._render_page(
                "Buscar grupos",
                (
                    "<div class='hero'>"
                    "<div><div class='kicker'>Busca de grupos</div><h1>Encontre links de WhatsApp em grupos do Facebook</h1>"
                    "<p>Informe o tipo de grupo. A busca respeita esse texto, evita repetir grupos já conferidos e só reaproveita links salvos quando combinam com o objetivo.</p>"
                    "<div class='hero-actions'><a class='button secondary' href='/'>Atualizar</a></div></div>"
                    "<div class='search-panel'>"
                    "<h2>Nova busca</h2>"
                    "<form method='post' action='/jobs/create' onsubmit=\"const b=this.querySelector('button[type=submit]');if(b){b.disabled=true;b.textContent='Iniciando...';}\">"
                    "<input type='hidden' name='sources' value='facebook_groups' />"
                    "<input type='hidden' name='storage_state_path' value='facebook_state.json' />"
                    "<input type='hidden' name='headless' value='true' />"
                    "<input type='hidden' name='start_now' value='true' />"
                    "<input type='hidden' name='fast_start' value='true' />"
                    "<input type='hidden' name='limit' value='3' />"
                    "<input type='hidden' name='rounds' value='1' />"
                    "<div><label>O que procurar?</label><textarea name='goal' required placeholder='Digite o tipo de grupo que quer encontrar'></textarea></div>"
                    "<div class='form-grid' style='margin-top:12px'>"
                    "<div><label>Regiao</label><select name='region'><option value='eua'>Estados Unidos</option><option value='brasil'>Brasil</option></select></div>"
                    "<div><label>Velocidade</label><select name='query_concurrency'><option value='6'>Normal</option><option value='5'>Mais leve</option><option value='7'>Mais rapida</option></select></div>"
                    "</div>"
                    "<div class='muted-row'><span>A IA gera os termos a partir do que voce digitou.</span><span>Facebook Groups</span></div>"
                    "<button class='button warning full' style='margin-top:14px' type='submit'>Comecar busca</button>"
                    "<details class='advanced'><summary>Ajustes avancados</summary>"
                    "<div style='margin-top:12px'><label>Como buscar?</label>"
                    "<label class='small' style='display:block;margin-top:8px'><input type='radio' name='search_scope' value='cities' checked /> Por cidades: combina cada termo com cidades escolhidas pela IA.</label>"
                    "<label class='small' style='display:block;margin-top:8px'><input type='radio' name='search_scope' value='terms' /> Somente termos: busca os termos direto, sem anexar cidade.</label>"
                    "</div>"
                    "<div class='form-grid compact'>"
                    "<div><label>Quantidade de termos</label><input name='terms_per_city' type='number' min='1' max='100' value='12' /><div class='small'>Por cidade quando usar cidades; total quando usar somente termos. Maximo 100.</div></div>"
                    "<div><label>Grupos abertos por termo</label><input name='groups_per_search' value='10' /><div class='small'>Quantos grupos do Facebook abrir para procurar convite WhatsApp.</div></div>"
                    "</div>"
                    "<div class='city-options' style='margin-top:14px'>"
                    "<div class='small' style='margin-bottom:8px'><strong>Configuracao de cidades</strong></div>"
                    "<div class='form-grid compact'>"
                    "<div><label>Tipo de cobertura</label><select name='city_strategy' data-city-input='true'><option value='all'>Cobertura ampla</option><option value='hotspots'>Hotspots principais</option><option value='capitals'>Capitais</option></select></div>"
                    "<div><label>Quantidade de cidades</label><input name='max_cities' value='20' data-city-input='true' /></div>"
                    "<div><label>Cidades manuais (opcional)</label><input name='cities' placeholder='ex: Miami, Orlando' data-city-input='true' /></div>"
                    "</div>"
                    "</div>"
                    "</details>"
                    "</form>"
                    "<script>"
                    "(()=>{const form=document.querySelector('form[action=\"/jobs/create\"]');if(!form)return;"
                    "const sync=()=>{const terms=form.querySelector('input[name=\"search_scope\"][value=\"terms\"]')?.checked;"
                    "form.querySelectorAll('.city-options').forEach(el=>{el.style.display=terms?'none':'';});"
                    "form.querySelectorAll('[data-city-input=\"true\"]').forEach(el=>{el.disabled=terms;});};"
                    "form.querySelectorAll('input[name=\"search_scope\"]').forEach(el=>el.addEventListener('change',sync));sync();})();"
                    "</script>"
                    "</div></div>"
                    "<div class='grid grid-4'>"
                    f"<div class='card metric'><div class='label'>Grupos validados</div><div class='value'>{len(saved_groups)}</div><div class='toolbar' style='margin-top:12px'><a class='button secondary' href='/groups'>Ver grupos</a><a class='button secondary' href='/groups.csv'>CSV</a></div></div>"
                    f"<div class='card metric'><div class='label'>Buscas rodando</div><div class='value'>{running_jobs}</div></div>"
                    f"<div class='card metric'><div class='label'>Links desta lista</div><div class='value'>{total_final}</div></div>"
                    f"<div class='card metric'><div class='label'>Buscas feitas</div><div class='value'>{len(jobs)}</div></div>"
                    "</div>"
                    "<div class='section-title'><h2>Buscas recentes</h2></div>"
                    "<div class='table-wrap'><table><thead><tr><th>Busca</th><th>Status</th><th>Progresso</th><th>Links</th><th>Acoes</th></tr></thead><tbody>"
                    + "".join(jobs_table_rows) +
                    "</tbody></table></div>"
                    "<details class='advanced' style='margin-top:18px'><summary>Ferramentas avancadas</summary>"
                    "<div class='toolbar' style='margin-top:12px'>"
                    f"<a class='button secondary' href='/supervisor'>Abrir supervisor</a>"
                    f"<span class='small'>Supervisor: {html.escape(self._status_label(str(supervisor['status'])))} · backlog {supervisor['backlog_open']}</span>"
                    "</div></details>"
                ),
            )
            return self._send_html(body)

        if parsed.path == "/groups.csv":
            return self._send_csv("grupos-validados.csv", serialize_saved_groups_csv(load_saved_group_rows()))

        if parsed.path == "/groups":
            saved_groups = load_saved_group_rows()
            group_cards = []
            for row in saved_groups:
                group_name = compact_whitespace(row.get("group_name", "")) or "Grupo validado"
                if row.get("group_image"):
                    photo_html = (
                        f"<img class='group-photo' loading='lazy' alt='' "
                        f"src='{html.escape(row.get('group_image', ''))}'>"
                    )
                else:
                    photo_html = "<div class='group-placeholder'>WG</div>"
                group_cards.append(
                    "<div class='group-row'>"
                    f"{photo_html}"
                    f"<div><strong>{html.escape(group_name)}</strong>"
                    f"<div class='mono'>{html.escape(row.get('link', ''))}</div>"
                    f"<div class='small'>{html.escape(row.get('termo_busca', ''))} · {html.escape(row.get('fonte', ''))} · {html.escape(self._format_datetime(row.get('last_seen_at', '')))}</div></div>"
                    f"<a class='button secondary' target='_blank' rel='noopener noreferrer' href='{html.escape(row.get('link', ''))}'>Abrir</a>"
                    "</div>"
                )
            body = self._render_page(
                "Grupos validados",
                (
                    "<div class='hero'>"
                    "<div><div class='kicker'>Grupos encontrados</div><h1>Grupos validados</h1>"
                    "<p>Somente convites de grupo WhatsApp com nome ou foto confirmados entram nesta lista.</p></div>"
                    "<div class='toolbar'><a class='button secondary' href='/'>Voltar</a><a class='button secondary' href='/groups.csv'>Baixar CSV</a></div>"
                    "</div>"
                    "<div class='grid grid-3'>"
                    f"<div class='card metric'><div class='label'>Grupos nesta lista</div><div class='value'>{len(saved_groups)}</div></div>"
                    "<div class='card metric'><div class='label'>Filtro</div><div class='value' style='font-size:22px'>grupo + nome/foto</div></div>"
                    "<div class='card metric'><div class='label'>Origem</div><div class='value' style='font-size:22px'>jobs validados</div></div>"
                    "</div>"
                    "<div class='section-title'><h2>Lista de grupos</h2></div>"
                    "<div class='group-list'>"
                    + "".join(group_cards or ["<div class='small'>Nenhum grupo validado ainda.</div>"]) +
                    "</div>"
                ),
            )
            return self._send_html(body)

        if parsed.path == "/history.csv":
            history_rows = load_csv_rows(RESULTS_HISTORY_FILE)
            history_records = [AdRecord(**row) for row in history_rows]
            unique_history, _ = deduplicate(history_records)
            return self._send_csv("links-salvos.csv", serialize_ad_records_csv(unique_history))

        if parsed.path == "/supervisor":
            supervisor = build_supervisor_summary()
            reports = supervisor["reports"]
            backlog_items = supervisor["backlog_items"]
            current_report = reports[0] if reports else {}
            current_notes = current_report.get("notes", [])
            running_job_health = supervisor["metrics"].get("running_job_health", [])
            running_job_diagnostics = supervisor["metrics"].get("running_job_diagnostics", [])
            report_rows = []
            for report in reports:
                report_rows.append(
                    "<tr>"
                    f"<td>{html.escape(str(report.get('cycle_id', '')))}</td>"
                    f"<td>{html.escape(str(report.get('decision', '')))}</td>"
                    f"<td>{html.escape(str(report.get('launched_job_id', '')))}</td>"
                    f"<td>{html.escape(', '.join(report.get('notes', [])[:2]))}</td>"
                    "</tr>"
                )
            backlog_rows = []
            for item in backlog_items:
                backlog_rows.append(
                    "<tr>"
                    f"<td>{html.escape(str(item.get('priority', '')))}</td>"
                    f"<td>{html.escape(str(item.get('category', '')))}</td>"
                    f"<td>{html.escape(str(item.get('hypothesis', '')))}</td>"
                    f"<td><div>{html.escape(str(item.get('recommended_change', '')))}</div><div class='small mono'>{html.escape(str(item.get('prompt_for_codex', '')))}</div></td>"
                    "</tr>"
                )
            top_sources = "".join(
                f"<div class='list-item'><div>{html.escape(str(item['label']))}</div><div class='small'>{item['count']}</div></div>"
                for item in supervisor["metrics"].get("top_sources", [])[:6]
            ) or "<div class='card small'>Sem dados ainda.</div>"
            top_cities = "".join(
                f"<div class='list-item'><div>{html.escape(str(item['label']))}</div><div class='small'>{item['count']}</div></div>"
                for item in supervisor["metrics"].get("top_cities", [])[:6]
            ) or "<div class='card small'>Sem dados ainda.</div>"
            health_rows = []
            for item in running_job_health[:6]:
                health_rows.append(
                    "<tr>"
                    f"<td>{html.escape(str(item['job_id']))}</td>"
                    f"<td>{html.escape(str(item['last_event']))}</td>"
                    f"<td>{html.escape(str(item['seconds_since_last_event']))}s</td>"
                    f"<td>{html.escape(str(item['zero_result_ratio']))}</td>"
                    f"<td>{'sim' if item.get('blocked') else 'não'}</td>"
                    "</tr>"
                )
            diagnostics_cards = []
            for diagnostics in running_job_diagnostics[:2]:
                diag_rows = []
                for stat in diagnostics.get("source_stats", []):
                    diag_rows.append(
                        "<tr>"
                        f"<td>{html.escape(str(stat.get('source', '')))}</td>"
                        f"<td>{int(stat.get('completed', 0) or 0)}</td>"
                        f"<td>{int(stat.get('candidates_total', 0) or 0)}</td>"
                        f"<td>{int(stat.get('records_total', 0) or 0)}</td>"
                        f"<td>{html.escape(str(stat.get('zero_ratio', 0.0)))}</td>"
                        "</tr>"
                    )
                diagnostics_cards.append(
                    "<div class='card' style='margin-top:16px'>"
                    f"<div><strong>Diagnóstico do job {html.escape(str(diagnostics.get('job_id', '')))}</strong></div>"
                    "<div class='table-wrap' style='margin-top:10px'><table><thead><tr><th>Fonte</th><th>Concluídas</th><th>Candidatos</th><th>Links</th><th>Zero ratio</th></tr></thead><tbody>"
                    + "".join(diag_rows or ["<tr><td colspan='5' class='small'>Sem estatísticas.</td></tr>"])
                    + "</tbody></table></div>"
                    f"<div class='small' style='margin-top:10px'>Sinais: {html.escape(', '.join(diagnostics.get('signals', [])[:8]) or 'nenhum')}</div>"
                    f"<div class='small' style='margin-top:8px'>Padrões: {html.escape(json.dumps(diagnostics.get('pattern_counts', {}), ensure_ascii=False))}</div>"
                    f"<div class='small' style='margin-top:8px'>Estratégia sugerida: {html.escape(' | '.join(diagnostics.get('recommendations', [])[:3]) or 'sem recomendação ainda')}</div>"
                    "</div>"
                )
            inspector_cards = []
            for item in supervisor.get("inspector_answers", [])[:3]:
                inspector_cards.append(
                    "<div class='card' style='margin-top:16px'>"
                    f"<div><strong>{html.escape(str(item.get('question', '')))}</strong></div>"
                    f"<div class='small' style='margin-top:10px'>{html.escape(str(item.get('answer', '')))}</div>"
                    "</div>"
                )
            body = self._render_page(
                "Supervisor",
                (
                    "<div class='hero'>"
                    "<div><div class='kicker'>Supervisor</div><h1>Agente de acompanhamento</h1>"
                    "<p>Monitora jobs, lança novas rodadas e gera backlog técnico acionável para outra IA/Codex.</p></div>"
                    "<div class='toolbar'>"
                    "<a class='button secondary' href='/'>Voltar</a>"
                    "<form class='inline' method='post' action='/supervisor/start'><button class='button warning' type='submit'>Iniciar loop</button></form>"
                    "<form class='inline' method='post' action='/supervisor/cycle'><button class='button secondary' type='submit'>Rodar 1 ciclo</button></form>"
                    "<form class='inline' method='post' action='/supervisor/stop'><button class='button secondary' type='submit'>Parar</button></form>"
                    "</div></div>"
                    "<div class='grid grid-4'>"
                    f"<div class='card metric'><div class='label'>Status</div><div class='value' style='font-size:24px'><span class='pill {self._status_class(str(supervisor['status']))}'>{html.escape(str(supervisor['status']))}</span></div></div>"
                    f"<div class='card metric'><div class='label'>Ciclos</div><div class='value'>{supervisor['cycle_count']}</div></div>"
                    f"<div class='card metric'><div class='label'>Job ativo</div><div class='value' style='font-size:18px'>{html.escape(str(supervisor['active_job_id']) or 'nenhum')}</div></div>"
                    f"<div class='card metric'><div class='label'>Backlog aberto</div><div class='value'>{supervisor['backlog_open']}</div></div>"
                    "</div>"
                    "<div class='section-title'><h2>Status atual</h2></div>"
                    f"<div class='card'><div><strong>Supervisor agora:</strong> {html.escape(str(supervisor['status']))}</div>"
                    f"<div class='small' style='margin-top:8px'>PID atual: {html.escape(str(supervisor['run_pid']))} · ativo: {'sim' if supervisor['runner_alive'] else 'não'}</div>"
                    f"<div class='small' style='margin-top:8px'>Último ciclo: {html.escape(str(supervisor['last_cycle_at'])) or 'nunca'}</div>"
                    f"<div class='small' style='margin-top:8px'>Decisão do último ciclo: {html.escape(str(current_report.get('decision', '')) or 'nenhuma')}</div>"
                    f"<div class='small' style='margin-top:8px'>Notas: {html.escape(' | '.join(current_notes) or 'sem notas')}</div></div>"
                    "<div class='job-grid' style='margin-top:24px'>"
                    "<div>"
                    "<div class='section-title'><h2>Relatórios recentes</h2></div>"
                    "<div class='table-wrap'><table><thead><tr><th>Ciclo</th><th>Decisão</th><th>Job</th><th>Notas</th></tr></thead><tbody>"
                    + "".join(report_rows or ["<tr><td colspan='4' class='small'>Sem relatórios ainda.</td></tr>"]) +
                    "</tbody></table></div>"
                    "<div class='section-title'><h2>Backlog técnico</h2></div>"
                    "<div class='table-wrap'><table><thead><tr><th>Prioridade</th><th>Categoria</th><th>Hipótese</th><th>Recomendação</th></tr></thead><tbody>"
                    + "".join(backlog_rows or ["<tr><td colspan='4' class='small'>Sem backlog ainda.</td></tr>"]) +
                    "</tbody></table></div>"
                    "</div>"
                    "<div>"
                    "<div class='section-title'><h2>Inspetor</h2></div>"
                    + "".join(inspector_cards or ["<div class='card small'>Sem respostas do inspetor ainda.</div>"]) +
                    "<div class='section-title'><h2>Top fontes</h2></div><div class='list'>" + top_sources + "</div>"
                    "<div class='section-title'><h2>Top cidades</h2></div><div class='list'>" + top_cities + "</div>"
                    "<div class='section-title'><h2>Saúde dos jobs em execução</h2></div>"
                    "<div class='table-wrap'><table><thead><tr><th>Job</th><th>Último evento</th><th>Sem progresso</th><th>Zero ratio</th><th>Bloqueia?</th></tr></thead><tbody>"
                    + "".join(health_rows or ["<tr><td colspan='5' class='small'>Sem jobs em execução.</td></tr>"]) +
                    "</tbody></table></div>"
                    + "".join(diagnostics_cards) +
                    "</div>"
                    "</div>"
                    "<div class='card small' style='margin-top:18px'>Os logs completos continuam salvos no backend para análise do supervisor, mas não são exibidos aqui para manter o painel leve.</div>"
                ),
                auto_refresh_seconds=4 if str(supervisor["status"]) in {"running", "stopping"} else 0,
            )
            return self._send_html(body)

        if parsed.path.startswith("/jobs/") and parsed.path.endswith("/csv"):
            job_id = parsed.path.strip("/").split("/")[1]
            try:
                paths = get_job_paths(job_id)
                job = load_job(job_id)
                payload = serialize_final_rows_csv(
                    filter_final_rows_for_job_goal(load_csv_rows(paths["final"]), str(job.get("goal", "")))
                )
            except FileNotFoundError:
                return self._send_html(self._render_page("Nao encontrado", "<div class='card'><h1>Job nao encontrado</h1></div>"), 404)
            return self._send_csv(f"{job_id}.csv", payload)

        if parsed.path.startswith("/jobs/"):
            job_id = parsed.path.split("/", 2)[2]
            try:
                summary = build_job_summary(job_id)
                paths = get_job_paths(job_id)
                job = load_job(job_id)
                queries = load_csv_rows(paths["queries"])
                candidates = load_csv_rows(paths["candidates"])
                unfiltered_final_rows = load_csv_rows(paths["final"])
                final_rows = filter_final_rows_for_job_goal(unfiltered_final_rows, str(job.get("goal", "")))
            except FileNotFoundError:
                return self._send_html(self._render_page("Nao encontrado", "<div class='card'><h1>Job nao encontrado</h1></div>"), 404)
            filtered_out_final_rows = bool(unfiltered_final_rows) and not final_rows
            progress_pct = int((summary["queries_completed"] / max(1, summary["queries_total"])) * 100)
            display_candidates = [row for row in candidates if candidate_row_matches_job_goal(row, str(job.get("goal", "")))]
            top_candidates = sorted(display_candidates, key=lambda row: float(row.get("score_total", "0") or 0), reverse=True)[:12]
            candidate_decisions = Counter(str(row.get("decision", "")) for row in candidates)
            reused_candidate_count = int(candidate_decisions.get("skip_recently_explored_reuse", 0))
            cooldown_skipped_count = int(candidate_decisions.get("skip_recently_explored", 0))
            opened_candidate_count = int(candidate_decisions.get("open", 0))
            reused_records_total = sum(
                int(row.get("records_found", "0") or 0)
                for row in candidates
                if str(row.get("decision", "")) == "skip_recently_explored_reuse"
            )

            def format_candidate_decision(decision: str) -> str:
                mapping = {
                    "open": "aberto",
                    "skip_recently_explored": "pulado (cooldown)",
                    "skip_recently_explored_reuse": "reuso de cooldown",
                    "skip_low_rule_score": "pulado (score baixo)",
                    "skip_low_rank": "pulado (ranking)",
                    "skip_reserved": "pulado (reservado)",
                    "skip_after_hit": "pulado (early stop)",
                    "pending": "pendente",
                }
                return mapping.get(decision, decision or "pendente")

            has_validated_rows = any((row.get("valid", "") or "").lower() in {"true", "false"} for row in final_rows)
            if final_rows:
                preview_rows = final_rows[:20]
            elif filtered_out_final_rows:
                preview_rows = []
            else:
                preview_rows = load_raw_preview_rows(paths["raw"], job_id, limit=20)
            preview_rows = hydrate_preview_rows_from_library(preview_rows, build_valid_group_library_lookup())
            successful_queries = sum(1 for row in queries if int(row.get("records_found", "0") or 0) > 0)
            if filtered_out_final_rows:
                successful_queries = 0
                reused_records_total = 0
            query_rows = []
            for row in queries[:40]:
                query_rows.append(
                    "<tr>"
                    f"<td>{html.escape(row.get('source',''))}</td>"
                    f"<td>{html.escape(row.get('city',''))}</td>"
                    f"<td>{html.escape(row.get('base_term',''))}</td>"
                    f"<td><span class='pill {self._status_class(row.get('status',''))}'>{html.escape(self._status_label(row.get('status','')))}</span></td>"
                    f"<td>{html.escape(row.get('records_found','0'))}</td>"
                    "</tr>"
                )
            candidate_items = []
            for row in top_candidates:
                decision = str(row.get("decision", "") or "")
                decision_label = format_candidate_decision(decision)
                candidate_items.append(
                    "<div class='list-item'>"
                    f"<div><div><strong>{html.escape(row.get('title','') or row.get('expanded_query',''))}</strong></div>"
                    f"<div class='small'>{html.escape(row.get('source',''))} · {html.escape(row.get('city',''))}</div>"
                    f"<div class='small mono'>{html.escape(row.get('url',''))}</div></div>"
                    f"<div><span class='pill {self._status_class(row.get('status',''))}'>{html.escape(self._status_label(row.get('status','')))}</span>"
                    f"<div class='small' style='margin-top:8px'>Pontuacao {html.escape(row.get('score_total','0'))}</div>"
                    f"<div class='small' style='margin-top:4px'>Acao: {html.escape(decision_label)}</div></div>"
                    "</div>"
                )
            final_preview = []
            for row in preview_rows[:20]:
                image_html = ""
                if row.get("group_image"):
                    image_html = f"<img src='{html.escape(row.get('group_image',''))}' alt='' style='width:42px;height:42px;border-radius:8px;object-fit:cover;border:1px solid var(--line);display:block'>"
                valid_value = str(row.get("valid", "") or "").lower()
                group_label = str(row.get("group_name", "") or "").strip()
                has_image = bool(str(row.get("group_image", "") or "").strip())
                if not group_label:
                    if valid_value == "true":
                        group_label = "Convite válido sem nome exposto" if has_image else "Convite válido sem metadado exposto"
                    elif valid_value == "false":
                        group_label = "Convite inválido"
                    else:
                        group_label = "Aguardando validação"
                term_raw = str(row.get("termo_busca", "") or "")
                term_base = compact_whitespace(term_raw.split("| reused_")[0])
                if "| reused_cache" in term_raw:
                    term_label = f"{term_base} · reaproveitado (cache)"
                elif "| reused_library" in term_raw:
                    term_label = f"{term_base} · reaproveitado (biblioteca)"
                else:
                    term_label = term_raw
                final_preview.append(
                    "<tr>"
                    f"<td>{image_html}</td>"
                    f"<td><div>{html.escape(group_label)}</div><div class='mono'>{html.escape(row.get('link',''))}</div></td>"
                    f"<td>{html.escape(term_label)}</td>"
                    f"<td>{html.escape(row.get('fonte',''))}</td>"
                    f"<td>{html.escape(row.get('valid','') or 'pendente')}</td>"
                    "</tr>"
                )
            action_html = (
                f"<form class='inline' method='post' action='/jobs/{html.escape(job_id)}/stop'><button class='button warning' type='submit'>Parar busca</button></form>"
                if str(summary["status"]) == "running"
                else f"<form class='inline' method='post' action='/jobs/{html.escape(job_id)}/run'><button class='button warning' type='submit'>Rodar de novo</button></form>"
            )
            revalidate_action_html = f"<form class='inline' method='post' action='/jobs/{html.escape(job_id)}/revalidate'><button class='button secondary' type='submit'>Atualizar nomes/fotos</button></form>"
            detail_goal = compact_whitespace(str(summary["goal"]))
            created_label = self._format_datetime(str(summary["created_at"]))
            ai_source = str(job.get("ai_terms_source", "") or "")
            ai_terms_resolved = bool(job.get("ai_terms_resolved"))
            ai_deferred = bool(job.get("deferred_ai_terms"))
            if ai_deferred and not ai_terms_resolved:
                ai_plan_label = "IA preparando termos"
            elif ai_source == "openai":
                ai_plan_label = "Termos gerados pela IA"
            elif ai_source == "fallback_rate_limited":
                ai_plan_label = "Limite da OpenAI atingido; usando fallback simples"
            elif ai_source == "fallback_auth_error":
                ai_plan_label = "Falha de autenticacao da OpenAI; usando fallback simples"
            elif ai_source == "fallback_openai_server_error":
                ai_plan_label = "OpenAI indisponivel no momento; usando fallback simples"
            elif ai_source.startswith("fallback"):
                ai_plan_label = "IA indisponivel; usando fallback simples"
            else:
                ai_plan_label = "Planejamento inicial"
            base_terms_preview = ", ".join(compact_whitespace(str(item)) for item in job.get("base_terms", [])[:6] if compact_whitespace(str(item)))
            job_cities = [compact_whitespace(str(item)) for item in job.get("cities", [])]
            city_mode = any(job_cities)
            terms_count = int(job.get('terms_per_city', DEFAULT_TERMS_PER_CITY) or DEFAULT_TERMS_PER_CITY)
            groups_count = int(job.get('top_k', {}).get('facebook_groups', DEFAULT_GROUPS_PER_SEARCH) or DEFAULT_GROUPS_PER_SEARCH)
            concurrency_count = int(job.get('query_concurrency', DEFAULT_QUERY_CONCURRENCY) or DEFAULT_QUERY_CONCURRENCY)
            coverage_label = (
                f"{len([item for item in job_cities if item])} cidades · {terms_count} termos/cidade · {groups_count} grupos/termo · {concurrency_count} paralelas"
                if city_mode
                else f"sem cidades · {terms_count} termos totais · {groups_count} grupos/termo · {concurrency_count} paralelas"
            )
            body = self._render_page(
                f"Busca {job_id}",
                (
                    "<div class='hero'>"
                    f"<div><div class='kicker'>Busca</div><h1>{html.escape(detail_goal)}</h1>"
                    f"<p class='small'>Criado em {html.escape(created_label)} · {html.escape(str(summary['region']))} · <span class='mono'>{html.escape(job_id)}</span></p></div>"
                    "<div class='toolbar'>"
                    "<a class='button secondary' href='/'>Voltar</a>"
                    f"<a class='button secondary' href='/jobs/{html.escape(job_id)}/csv'>Baixar CSV</a>"
                    f"{revalidate_action_html}"
                    f"{action_html}"
                    "</div></div>"
                    "<div class='grid grid-4'>"
                    f"<div class='card metric'><div class='label'>Status</div><div class='value' style='font-size:24px'><span class='pill {self._status_class(str(summary['status']))}'>{html.escape(self._status_label(str(summary['status'])))}</span></div></div>"
                    f"<div class='card metric'><div class='label'>Progresso</div><div class='value'>{progress_pct}%</div></div>"
                    f"<div class='card metric'><div class='label'>Links prontos</div><div class='value'>{summary['final_total']}</div></div>"
                    f"<div class='card metric'><div class='label'>Buscas com links</div><div class='value'>{successful_queries}</div></div>"
                    "</div>"
                    "<div class='grid grid-4' style='margin-top:14px'>"
                    f"<div class='card metric'><div class='label'>Grupos abertos</div><div class='value'>{opened_candidate_count}</div></div>"
                    f"<div class='card metric'><div class='label'>Ja conferidos</div><div class='value'>{cooldown_skipped_count}</div></div>"
                    f"<div class='card metric'><div class='label'>Carregados do historico</div><div class='value'>{reused_candidate_count}</div></div>"
                    f"<div class='card metric'><div class='label'>Links reaproveitados</div><div class='value'>{reused_records_total}</div></div>"
                    "</div>"
                    "<div class='card' style='margin-top:14px'>"
                    f"<div><strong>{html.escape(ai_plan_label)}</strong></div>"
                    f"<div class='small' style='margin-top:8px'>A busca parte do texto digitado e evita copiar termos antigos quando eles nao combinam com o objetivo.</div>"
                    f"<div class='small' style='margin-top:8px'>Cobertura: {html.escape(coverage_label)}</div>"
                    f"<div class='small' style='margin-top:8px'>Termos atuais: {html.escape(base_terms_preview or 'aguardando')}</div>"
                    "</div>"
                    f"<div class='section-title'><h2>{'Links encontrados' if has_validated_rows else 'Links encontrados ate agora'}</h2></div>"
                    "<div class='table-wrap'><table><thead><tr><th>Foto</th><th>Grupo / Link</th><th>Busca</th><th>Origem</th><th>Validacao</th></tr></thead><tbody>"
                    + "".join(final_preview or ["<tr><td colspan='5' class='small'>Ainda sem resultado consolidado.</td></tr>"]) +
                    "</tbody></table></div>"
                    "<details class='simple' style='margin-top:20px'><summary><strong>Detalhes das buscas</strong></summary>"
                    "<div class='table-wrap' style='margin-top:14px'><table><thead><tr><th>Fonte</th><th>Cidade</th><th>Termo</th><th>Status</th><th>Links</th></tr></thead><tbody>"
                    + "".join(query_rows) +
                    "</tbody></table></div></details>"
                    "<details class='simple' style='margin-top:20px'><summary><strong>Grupos avaliados</strong></summary>"
                    "<div class='list' style='margin-top:14px'>"
                    + "".join(candidate_items or ["<div class='small'>Ainda sem grupos avaliados.</div>"]) +
                    "</div></details>"
                    "<details class='advanced' style='margin-top:20px'><summary>Configuracao tecnica</summary>"
                    f"<pre class='mono' style='white-space:pre-wrap;overflow:auto;margin-top:14px'>{html.escape(json.dumps(job, ensure_ascii=False, indent=2))}</pre></details>"
                ),
                auto_refresh_seconds=4 if str(summary["status"]) in {"running", "stopping"} else 0,
            )
            return self._send_html(body)

        return self._send_html(self._render_page("Not found", "<div class='card'><h1>Pagina nao encontrada</h1></div>"), 404)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0") or 0)
        body = self.rfile.read(length).decode("utf-8")
        data = {key: values[0] for key, values in parse_qs(body).items()}

        if parsed.path == "/jobs/create":
            search_scope = compact_whitespace(data.get("search_scope", "cities")).lower()
            use_cities = search_scope != "terms"
            requested_cities = self._parse_cities_input(data.get("cities", "")) if use_cities else [""]
            max_cities = 0 if requested_cities else int(data.get("max_cities", str(DEFAULT_MAX_CITIES)) or DEFAULT_MAX_CITIES)
            goal = compact_whitespace(data.get("goal", "")) or "grupos de whatsapp"
            region = parse_region(data.get("region", "eua"))
            sources = parse_sources(data.get("sources", "facebook_groups"))
            duplicate_job_id = self._find_recent_active_job(goal, region, sources)
            if duplicate_job_id:
                return self._redirect(f"/jobs/{duplicate_job_id}")
            fast_start = parse_bool(data.get("fast_start", "true"))
            requested_term_count = max(1, min(MAX_TERMS_PER_SEARCH, int(data.get("terms_per_city", str(DEFAULT_TERMS_PER_CITY)) or DEFAULT_TERMS_PER_CITY)))
            base_terms = None
            if fast_start:
                base_terms = build_goal_base_terms(goal, region, limit=requested_term_count)
            job = create_job(
                goal=goal,
                region=region,
                sources=sources,
                city_strategy=parse_city_strategy(data.get("city_strategy", "all")) if use_cities else "all",
                cities=requested_cities,
                storage_state_path=data.get("storage_state_path", ""),
                ai_model=data.get("ai_model", "gpt-5-mini"),
                headless=parse_bool(data.get("headless", "true")),
                limit=int(data.get("limit", "3") or 3),
                rounds=int(data.get("rounds", "1") or 1),
                max_cities=max_cities,
                query_concurrency=int(data.get("query_concurrency", str(DEFAULT_QUERY_CONCURRENCY)) or DEFAULT_QUERY_CONCURRENCY),
                terms_per_city=requested_term_count,
                groups_per_search=int(data.get("groups_per_search", str(DEFAULT_GROUPS_PER_SEARCH)) or DEFAULT_GROUPS_PER_SEARCH),
                base_terms=base_terms,
                allow_ai_city_terms=not fast_start,
                deferred_ai_terms=fast_start,
            )
            if parse_bool(data.get("start_now", "true")):
                spawn_job_runner(str(job["job_id"]))
            return self._redirect(f"/jobs/{job['job_id']}")

        if parsed.path == "/supervisor/start":
            state = load_supervisor_state()
            pid = int(state.get("run_pid", 0) or 0)
            if not is_pid_running(pid):
                paths = get_supervisor_paths()
                with paths["run_log"].open("ab") as log_handle:
                    process = subprocess.Popen(
                        [sys.executable, str(Path(__file__).resolve()), "supervisor", "run"],
                        cwd=str(Path.cwd()),
                        stdout=log_handle,
                        stderr=log_handle,
                        start_new_session=True,
                    )
                state = load_supervisor_state()
                state["status"] = "running"
                state["run_pid"] = process.pid
                save_supervisor_state(state)
            return self._redirect("/supervisor")

        if parsed.path == "/supervisor/stop":
            request_stop_supervisor()
            return self._redirect("/supervisor")

        if parsed.path == "/supervisor/cycle":
            run_supervisor_cycle()
            return self._redirect("/supervisor")

        if parsed.path.startswith("/jobs/") and parsed.path.endswith("/run"):
            parts = parsed.path.strip("/").split("/")
            if len(parts) == 3:
                job_id = parts[1]
                spawn_job_runner(job_id)
                return self._redirect(f"/jobs/{job_id}")

        if parsed.path.startswith("/jobs/") and parsed.path.endswith("/stop"):
            parts = parsed.path.strip("/").split("/")
            if len(parts) == 3:
                job_id = parts[1]
                request_stop_job(job_id)
                return self._redirect(f"/jobs/{job_id}")

        if parsed.path.startswith("/jobs/") and parsed.path.endswith("/revalidate"):
            parts = parsed.path.strip("/").split("/")
            if len(parts) == 3:
                job_id = parts[1]
                run_async_entrypoint(revalidate_job_invite_metadata(job_id, force=False))
                return self._redirect(f"/jobs/{job_id}")

        return self._send_html("Not found", 404)


def serve_panel(host: str, port: int, open_firewall: bool = False) -> int:
    if open_firewall:
        try:
            subprocess.run(["firewall-cmd", "--add-port", f"{port}/tcp"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass
    ensure_job_dirs()
    server = ThreadingHTTPServer((host, port), JobDashboardHandler)
    print(f"Painel web em http://{host}:{port}")
    server.serve_forever()
    return 0


async def main_async(
    limit: int,
    headless: bool,
    region: str,
    terms: list[str],
    sources: list[str],
    cookies: list[dict] | None,
    storage_state_path: str | None,
    facebook_login_enabled: bool,
    use_ai: bool,
    ai_model: str,
    group_goal: str | None,
    ai_term_rounds: int,
    city_strategy: str,
    term_mode: str,
) -> int:
    logger = configure_logging()
    all_records: list[AdRecord] = []
    resolved_terms = terms[:]
    ai_reviews: dict[str, AIReview] = {}
    duplicates_removed = 0
    expired_removed = 0
    group_duplicates_removed = 0
    tried_terms: list[str] = []
    term_feedback: dict[str, int] = {}
    historical_cluster_feedback: dict[str, int] = {}
    expansion_targets: list[str] = []

    if RESULTS_FILE.exists():
        try:
            historical_rows = list(csv.DictReader(RESULTS_FILE.open(encoding="utf-8")))
            historical_records = [AdRecord(**row) for row in historical_rows]
            historical_cluster_feedback = summarize_cluster_history(historical_records)
            expansion_targets = derive_expansion_targets(historical_cluster_feedback, city_strategy)
            sync_snapshot_to_history(RESULTS_FILE, RESULTS_HISTORY_FILE)
        except Exception as exc:
            logger.exception("Falha ao resumir o historico de clusters do CSV: %s", exc)

    if term_mode == "city-only" and region == "eua":
        resolved_terms = get_city_seed_list(region, city_strategy)
        if not resolved_terms:
            resolved_terms = get_city_seed_list(region, "all")

    async with async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(headless=headless)
        except Error:
            install_chromium_browser()
            browser = await playwright.chromium.launch(headless=headless)
        try:
            if facebook_login_enabled:
                login_context = await create_context(browser, region, cookies, storage_state_path)
                try:
                    await facebook_login(login_context, logger)
                    cookies = await login_context.cookies()
                finally:
                    await login_context.close()
            api_key = os.environ.get("OPENAI_API_KEY", "").strip()
            total_rounds = ai_term_rounds if group_goal and api_key and term_mode == "ai" else 1

            for round_index in range(1, total_rounds + 1):
                if term_mode == "ai" and group_goal and api_key:
                    generated_terms = await asyncio.to_thread(
                        call_openai_generate_terms,
                        group_goal,
                        region,
                        sources,
                        city_strategy,
                        ai_model,
                        api_key,
                        historical_cluster_feedback,
                        expansion_targets,
                        tried_terms,
                        term_feedback,
                        round_index,
                    )
                    if generated_terms:
                        resolved_terms = generated_terms
                        print_progress(
                            "ai_terms_generated",
                            rodada=round_index,
                            objetivo=group_goal,
                            termos=resolved_terms,
                        )
                elif term_mode == "ai" and group_goal and not api_key and round_index == 1:
                    print("OPENAI_API_KEY nao definida; geracao IA de termos ignorada.", file=sys.stderr)

                for source in sources:
                    for term in resolved_terms:
                        print(
                            json.dumps(
                                {
                                    "status": "running",
                                    "fonte": source,
                                    "termo_busca": term,
                                    "limite": limit,
                                    "regiao": region,
                                    "country": LOCATION_PROFILES[region]["country"],
                                    "rodada": round_index,
                                },
                                ensure_ascii=False,
                            )
                        )
                        try:
                            if source == "ad_library":
                                records = await run_term(browser, term, limit, region, cookies, storage_state_path, logger)
                            elif source == "facebook_groups":
                                records = await run_facebook_groups_term(browser, term, region, cookies, storage_state_path, logger)
                            elif source == "facebook_marketplace":
                                records = await run_facebook_marketplace_term(browser, term, region, cookies, storage_state_path, logger)
                            else:
                                records = await run_google_dork_term(browser, term, region, cookies, storage_state_path, logger)
                            all_records.extend(records)
                            term_feedback[term] = term_feedback.get(term, 0) + len(records)
                            if term not in tried_terms:
                                tried_terms.append(term)
                            unique_so_far, duplicates_so_far = deduplicate(all_records)
                            save_csv(unique_so_far, RESULTS_FILE)
                            append_csv(records, RESULTS_HISTORY_FILE)
                            print_progress(
                                "partial_save",
                                fonte=source,
                                termo_busca=term,
                                rodada=round_index,
                                encontrados_termo=len(records),
                                registros_unicos=len(unique_so_far),
                                duplicatas_removidas=duplicates_so_far,
                            )
                        except Exception as exc:
                            logger.exception("Falha geral na fonte '%s' com termo '%s': %s", source, term, exc)
                        await random_delay()
            unique_records, duplicates_removed = deduplicate(all_records)
            unique_records, expired_removed, group_duplicates_removed, _inspections = await finalize_records(
                browser,
                region,
                unique_records,
                logger,
            )
            save_csv(unique_records, RESULTS_FILE)
            append_csv(unique_records, RESULTS_HISTORY_FILE)

            if use_ai and unique_records:
                api_key = os.environ.get("OPENAI_API_KEY", "").strip()
                if not api_key:
                    print("OPENAI_API_KEY nao definida; analise IA ignorada.", file=sys.stderr)
                else:
                    print(json.dumps({"status": "ai_review", "total_registros": len(unique_records)}, ensure_ascii=False))
                    ai_reviews = await review_records_with_ai(unique_records, api_key, ai_model, logger)
                    save_ai_csv(unique_records, ai_reviews, RESULTS_AI_FILE)
        finally:
            await browser.close()

    unique_records, _ = deduplicate(all_records)

    print(f"Total encontrado: {len(unique_records)}")
    print(f"Duplicatas removidas: {duplicates_removed}")
    print(f"Duplicatas por grupo removidas: {group_duplicates_removed}")
    print(f"Links expirados removidos: {expired_removed}")
    print(f"Arquivo gerado: {RESULTS_FILE.resolve()}")
    if ai_reviews:
        print(f"Arquivo IA gerado: {RESULTS_AI_FILE.resolve()}")
    if ERRORS_FILE.exists() and ERRORS_FILE.stat().st_size > 0:
        print(f"Log de erros: {ERRORS_FILE.resolve()}")

    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Extrai links de grupos do WhatsApp da Facebook Ad Library."
    )
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="Limite de anuncios por termo.")
    parser.add_argument(
        "--headless",
        type=parse_bool,
        default=True,
        help="Executa Chromium em modo headless. Use 'false' para debug visual.",
    )
    parser.add_argument(
        "--region",
        type=parse_region,
        default="brasil",
        help="Geolocalizacao e pais da busca: brasil ou eua.",
    )
    parser.add_argument(
        "--term",
        action="append",
        dest="terms",
        help="Termo de busca customizado. Pode ser informado varias vezes.",
    )
    parser.add_argument(
        "--terms-file",
        help="Arquivo texto com um termo de busca por linha.",
    )
    parser.add_argument(
        "--sources",
        type=parse_sources,
        default=DEFAULT_SOURCES,
        help=f"Fontes separadas por virgula: {','.join(SUPPORTED_SOURCES)}.",
    )
    parser.add_argument(
        "--preset",
        default="",
        help="Preset de execucao. Use 'broad' para repetir o baseline vencedor amplo.",
    )
    parser.add_argument(
        "--cookies-file",
        help="Arquivo local com cookies do Facebook em JSON ou formato tabular exportado do navegador.",
    )
    parser.add_argument(
        "--storage-state",
        help="Arquivo storage_state JSON exportado do Playwright com uma sessao autenticada.",
    )
    parser.add_argument(
        "--facebook-login",
        type=parse_bool,
        default=False,
        help="Faz login no Facebook com FB_EMAIL e FB_PASSWORD e pede o codigo 2FA no terminal se necessario.",
    )
    parser.add_argument(
        "--use-ai",
        type=parse_bool,
        default=False,
        help="Executa uma analise opcional com OpenAI usando OPENAI_API_KEY.",
    )
    parser.add_argument(
        "--ai-model",
        default="gpt-5-mini",
        help="Modelo OpenAI usado na analise opcional.",
    )
    parser.add_argument(
        "--group-goal",
        help="Descricao livre do tipo de grupo desejado; a IA gera os termos de busca automaticamente.",
    )
    parser.add_argument(
        "--ai-term-rounds",
        type=int,
        default=1,
        help="Numero de rodadas de geracao e refinamento de termos quando --group-goal estiver ativo.",
    )
    parser.add_argument(
        "--city-strategy",
        type=parse_city_strategy,
        default="all",
        help="Base geografica para a IA: hotspots, capitals ou hotspots+capitals.",
    )
    parser.add_argument(
        "--term-mode",
        type=parse_term_mode,
        default="ai",
        help="Modo de termos: ai ou city-only.",
    )
    return parser.parse_args()


def parse_job_cli(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="scraper.py job", description="Gerencia jobs persistidos do scraper.")
    subparsers = parser.add_subparsers(dest="job_command", required=True)

    create_parser = subparsers.add_parser("create", help="Cria um novo job.")
    create_parser.add_argument("--goal", default="grupos de brasileiros nos estados unidos")
    create_parser.add_argument("--region", type=parse_region, default="eua")
    create_parser.add_argument("--sources", type=parse_sources, default=DEFAULT_SOURCES)
    create_parser.add_argument("--city-strategy", type=parse_city_strategy, default="all")
    create_parser.add_argument("--storage-state", default="facebook_state.json")
    create_parser.add_argument("--ai-model", default="gpt-5-mini")
    create_parser.add_argument("--headless", type=parse_bool, default=True)
    create_parser.add_argument("--limit", type=int, default=3)
    create_parser.add_argument("--rounds", type=int, default=1)
    create_parser.add_argument("--max-cities", type=int, default=0)
    create_parser.add_argument("--query-concurrency", type=int, default=DEFAULT_QUERY_CONCURRENCY)
    create_parser.add_argument("--terms-per-city", type=int, default=DEFAULT_TERMS_PER_CITY)
    create_parser.add_argument("--groups-per-search", type=int, default=DEFAULT_GROUPS_PER_SEARCH)
    create_parser.add_argument("--base-term", action="append", dest="base_terms")

    run_parser = subparsers.add_parser("run", help="Executa ou retoma um job.")
    run_parser.add_argument("--job-id", required=True)

    stop_parser = subparsers.add_parser("stop", help="Solicita parada de um job.")
    stop_parser.add_argument("--job-id", required=True)

    inspect_parser = subparsers.add_parser("inspect", help="Mostra resumo de um job.")
    inspect_parser.add_argument("--job-id", required=True)

    export_parser = subparsers.add_parser("export", help="Exporta o CSV final de um job.")
    export_parser.add_argument("--job-id", required=True)
    export_parser.add_argument("--output", default="")

    revalidate_parser = subparsers.add_parser("revalidate", help="Revalida metadados dos convites do WhatsApp.")
    revalidate_parser.add_argument("--job-id", default="")
    revalidate_parser.add_argument("--all", action="store_true")
    revalidate_parser.add_argument("--force", type=parse_bool, default=False)

    subparsers.add_parser("rebuild-indexes", help="Reconstrói blacklist/cooldown de grupos e a biblioteca global a partir dos jobs.")

    list_parser = subparsers.add_parser("list", help="Lista jobs.")
    list_parser.add_argument("--json", type=parse_bool, default=False)

    return parser.parse_args(argv)


def parse_supervisor_cli(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="scraper.py supervisor", description="Supervisor autonomo de jobs e backlog tecnico.")
    subparsers = parser.add_subparsers(dest="supervisor_command", required=True)

    run_parser = subparsers.add_parser("run", help="Executa o loop continuo do supervisor.")
    run_parser.add_argument("--interval", type=int, default=DEFAULT_SUPERVISOR_INTERVAL)
    run_parser.add_argument("--ai-model", default="gpt-5-mini")

    cycle_parser = subparsers.add_parser("cycle", help="Executa apenas um ciclo.")
    cycle_parser.add_argument("--ai-model", default="gpt-5-mini")

    subparsers.add_parser("inspect", help="Mostra resumo do supervisor.")
    subparsers.add_parser("stop", help="Solicita parada do supervisor.")

    return parser.parse_args(argv)


def parse_serve_cli(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="scraper.py serve", description="Painel web do scraper.")
    parser.add_argument("--host", default=DEFAULT_PANEL_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PANEL_PORT)
    parser.add_argument("--open-firewall", type=parse_bool, default=False)
    return parser.parse_args(argv)


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "job":
        args = parse_job_cli(sys.argv[2:])
        if args.job_command == "create":
            job = create_job(
                goal=args.goal,
                region=args.region,
                sources=args.sources,
                city_strategy=args.city_strategy,
                cities=None,
                storage_state_path=args.storage_state,
                ai_model=args.ai_model,
                headless=args.headless,
                limit=args.limit,
                rounds=args.rounds,
                base_terms=args.base_terms,
                max_cities=args.max_cities,
                query_concurrency=args.query_concurrency,
                terms_per_city=args.terms_per_city,
                groups_per_search=args.groups_per_search,
            )
            print(json.dumps(build_job_summary(job["job_id"]), ensure_ascii=False))
            return 0
        if args.job_command == "run":
            return run_async_entrypoint(run_job(args.job_id))
        if args.job_command == "stop":
            request_stop_job(args.job_id)
            print(json.dumps(build_job_summary(args.job_id), ensure_ascii=False, indent=2))
            return 0
        if args.job_command == "inspect":
            print(json.dumps(build_job_summary(args.job_id), ensure_ascii=False, indent=2))
            return 0
        if args.job_command == "export":
            target = Path(args.output) if args.output else None
            exported = export_job(args.job_id, target)
            print(str(exported.resolve()))
            return 0
        if args.job_command == "revalidate":
            if args.all:
                result = run_async_entrypoint(revalidate_all_jobs_invite_metadata(force=args.force))
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0
            if not args.job_id:
                print("--job-id ou --all é obrigatório para revalidate", file=sys.stderr)
                return 2
            result = run_async_entrypoint(revalidate_job_invite_metadata(args.job_id, force=args.force))
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.job_command == "rebuild-indexes":
            print(json.dumps(rebuild_optimizer_state_from_jobs(), ensure_ascii=False, indent=2))
            return 0
        if args.job_command == "list":
            summaries = [build_job_summary(job_id) for job_id in list_job_ids()]
            if args.json:
                print(json.dumps(summaries, ensure_ascii=False, indent=2))
            else:
                for item in summaries:
                    print(
                        f"{item['job_id']} status={item['status']} queries={item['queries_completed']}/{item['queries_total']} final={item['final_total']}"
                    )
            return 0

    if len(sys.argv) > 1 and sys.argv[1] == "supervisor":
        args = parse_supervisor_cli(sys.argv[2:])
        if args.supervisor_command == "run":
            return run_supervisor_loop(interval_seconds=args.interval, ai_model=args.ai_model)
        if args.supervisor_command == "cycle":
            report = run_supervisor_cycle(ai_model=args.ai_model)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        if args.supervisor_command == "inspect":
            print(json.dumps(build_supervisor_summary(), ensure_ascii=False, indent=2))
            return 0
        if args.supervisor_command == "stop":
            request_stop_supervisor()
            print(json.dumps(build_supervisor_summary(), ensure_ascii=False, indent=2))
            return 0

    if len(sys.argv) > 1 and sys.argv[1] == "serve":
        args = parse_serve_cli(sys.argv[2:])
        return serve_panel(args.host, args.port, args.open_firewall)

    args = parse_args()
    try:
        apply_preset(args)
    except argparse.ArgumentTypeError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if args.limit <= 0:
        print("--limit deve ser maior que zero", file=sys.stderr)
        return 2
    if args.ai_term_rounds <= 0:
        print("--ai-term-rounds deve ser maior que zero", file=sys.stderr)
        return 2

    try:
        terms = resolve_search_terms(args.terms, args.terms_file, args.region)
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if not terms:
        print("Nenhum termo de busca valido foi informado.", file=sys.stderr)
        return 2

    try:
        cookies = load_cookies_file(args.cookies_file) if args.cookies_file else None
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"Falha ao carregar cookies: {exc}", file=sys.stderr)
        return 2

    try:
        return asyncio.run(
            main_async(
                limit=args.limit,
                headless=args.headless,
                region=args.region,
                terms=terms,
                sources=args.sources,
                cookies=cookies,
                storage_state_path=args.storage_state,
                facebook_login_enabled=args.facebook_login,
                use_ai=args.use_ai,
                ai_model=args.ai_model,
                group_goal=args.group_goal,
                ai_term_rounds=args.ai_term_rounds,
                city_strategy=args.city_strategy,
                term_mode=args.term_mode,
            )
        )
    except KeyboardInterrupt:
        print("Execucao interrompida pelo usuario.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
