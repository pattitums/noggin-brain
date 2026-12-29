"""Core settings, read from environment variables (see .env.example).
Each plugin reads its own settings in plugins/<id>/settings.py."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

from . import overrides

# Values saved from the dashboard's Settings tab win over .env (core/overrides.py).
overrides.apply()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Where the SQLite file (memories, activity log, OAuth tokens) lives.
    data_dir: str = "/data"

    # Shared secret clients send as "Authorization: Bearer <token>" (the dashboard's password).
    # Empty: only the setup guide works until a password is set, unless ALLOW_NO_PASSWORD is true.
    api_token: str = ""
    # true: with no API_TOKEN, everything is open to whoever can reach the ports (tests, a dev
    # machine). Leave false: a new install then needs its setup code before anything else works.
    allow_no_password: bool = False

    # Public URL of the backend as the browser sees it (used for OAuth redirects).
    public_base_url: str = "http://localhost:8080"
    # Where to send the browser after a sign-in finishes.
    dashboard_url: str = "http://localhost:8080"
    timezone: str = "UTC"

    # Who Noggin belongs to, how money is written and the language for voice capture.
    owner_name: str = ""          # e.g. "Alex"; prompts say "the user" when empty
    currency: str = "USD"         # ISO 4217 code, e.g. PHP, EUR
    locale: str = "en-US"         # BCP 47, e.g. en-PH; used for number formats and speech

    # The GitHub repository that "Send feedback" in the dashboard opens issues and discussions in.
    # A fork can point it at its own repository; empty hides the feedback links.
    feedback_url: str = "https://github.com/pattitums/noggin-brain"

    # Spaces: separate copies of everything (sources, memory, chats, synced documents) in one
    # install, e.g. SPACES=Work. The main space is named SPACE_NAME and uses the settings below;
    # another space reads the same settings with its id in front (WORK_EXAMPLE_TOKEN). See core/spaces.py.
    space_name: str = "Personal"
    spaces: str = ""  # other spaces, comma-separated, e.g. "Work". Each gets its own settings and data.

    # Which plugins to load: "all", or a comma-separated list of plugin ids.
    plugins: str = "all"
    # Run scheduled plugin jobs (bill reminders, morning brief) inside the backend.
    scheduler: bool = True

    # --- Brain (LLM) ---
    llm_provider: str = "anthropic"  # "anthropic" or "openai_compat"
    llm_model: str = "claude-opus-5-6"
    llm_effort: str = "medium"  # low | medium | high | xhigh | max (Claude only)
    anthropic_api_key: str = ""  # from console.anthropic.com > API keys; needed for Claude models
    # For "openai_compat": any OpenAI-style /chat/completions server
    # (OpenAI, Ollama at http://host.docker.internal:11434/v1, LM Studio, OpenRouter...).
    openai_compat_base_url: str = "https://api.openai.com/v1"
    openai_compat_api_key: str = ""  # the key for OPENAI_COMPAT_BASE_URL; empty for Ollama and LM Studio

    # --- Local tier (optional): a smaller, cheaper model for easy jobs ---
    # Empty model turns the local tier off: every job uses the provider above (the frontier tier).
    llm_local_model: str = ""        # e.g. qwen3:8b on Ollama, or claude-haiku-5-5
    # "ollama" (on your computer), "anthropic" (a cheaper Claude, same ANTHROPIC_API_KEY)
    # or "openai_compat" (any OpenAI-style host, e.g. Groq or DeepInfra, at LLM_LOCAL_URL).
    llm_local_provider: str = "ollama"
    # Ollama's own API (not /v1). From Docker on a Mac, the host is host.docker.internal.
    # For openai_compat, the host's /v1 URL.
    llm_local_url: str = "http://host.docker.internal:11434"
    llm_local_api_key: str = ""      # openai_compat only
    llm_local_effort: str = "low"    # anthropic only
    llm_local_context: int = 16384   # tokens; Ollama's own default (4k on small machines) is too short for the tools
    llm_local_think: str = ""        # "false" turns thinking off (faster) on models that think, such as qwen3
    # true if the local model reads images (always true for anthropic); otherwise image jobs use the frontier
    llm_local_vision: bool = False
    llm_local_timeout: float = 180   # seconds per request before falling back to the frontier
    # Per-job overrides, e.g. "capture=frontier,chat=local". Jobs pick their own default tier:
    # local, middle or frontier. A job starts there and climbs toward the frontier if it needs to.
    llm_routes: str = ""
    # --- Middle models (optional): rungs between the local tier and the frontier, smallest first ---
    # e.g. "claude-sonnet-5-6"; "openai_compat:<model>" (at OPENAI_COMPAT_BASE_URL) or "ollama:<model>" also work.
    llm_middle_models: str = ""
    llm_middle_effort: str = "medium"  # anthropic only
    # Give every model below the frontier an `escalate` tool to hand a job up when it isn't sure.
    llm_escalate_tool: bool = True

    # --- Risky changes: the brain asks first, and its changes can be undone (core/changes.py) ---
    brain_confirm_deletes: bool = True  # deleting anything waits for your OK
    # More changes than this in one reply wait for your OK (0 = never ask for batches)
    brain_confirm_over: int = 5
    # Photos you capture are kept this many days, so a reply to the capture ("that was 500, not 50")
    # shows the brain the photo again. 0 keeps none. Kept in DATA_DIR/images, per space (core/images.py).
    brain_keep_images_days: int = 14

    # --- Voice input (the mic in the brain chat and the capture box; core/voice.py) ---
    # By default the browser turns speech into text. Chrome and Edge do it on the device when they can,
    # otherwise on their maker's servers; Safari uses Apple's. Set VOICE_URL to keep audio on your own
    # machines instead: any OpenAI-compatible /v1/audio/transcriptions server, such as a local Whisper.
    voice_url: str = ""              # e.g. http://host.docker.internal:8000/v1 (a local Whisper server)
    voice_model: str = "whisper-1"   # the model name that server expects
    voice_api_key: str = ""          # only for an online service
    voice_on_device_only: bool = False  # true: the browser mic works only when speech stays on the device

    # --- Semantic search: find memories, activity and documents by meaning ---
    # Works out of the box with a small built-in model that runs in the backend (no setup, no key).
    # Set EMBED_MODEL to use Ollama or an embedding API instead; it wins over the built-in one.
    embed_builtin: bool = True  # use the built-in model when EMBED_MODEL is empty; false = match words only
    # The built-in model (downloaded once, about 120 MB, into the data volume): any fastembed model name works.
    embed_builtin_model: str = "intfloat/multilingual-e5-small"
    embed_threads: int = 2  # CPU threads the built-in model may use
    embed_model: str = ""            # e.g. embeddinggemma on Ollama, or text-embedding-3-small; empty = built-in
    embed_provider: str = "ollama"   # "ollama" or "openai_compat" (OpenAI, Voyage, ... /embeddings)
    embed_url: str = ""              # empty: LLM_LOCAL_URL for ollama, OPENAI_COMPAT_BASE_URL otherwise
    embed_api_key: str = ""          # openai_compat only; empty uses OPENAI_COMPAT_API_KEY
    # Some models want a prefix on queries and on documents (see docs/setup.md). The built-in model sets its own.
    embed_query_prefix: str = ""
    embed_doc_prefix: str = ""  # put before each document; see EMBED_QUERY_PREFIX
    embed_min_score: float = 0.3     # cosine similarity below this doesn't count as a match
    embed_timeout: float = 30  # seconds to wait for the embedding server

    # --- Memory suggestions: after a chat goes quiet, the brain suggests memories to keep ---
    memory_suggest: bool = True  # suggest memories to keep after each chat, in the Memory tab
    memory_suggest_idle: float = 5   # minutes without a new message before a chat is read

    # --- MCP server (optional): Claude apps use the brain's tools and memory at /api/mcp ---
    mcp_enabled: bool = False  # let Claude apps connect at /api/mcp (needs MCP_TOKEN or API_TOKEN)
    mcp_token: str = ""              # bearer token for MCP clients; empty uses API_TOKEN. One of them is required.
    mcp_tools: str = "all"           # "all", or a comma-separated list of tool names to offer
    mcp_exclude: str = ""            # tool names to hide, e.g. "calendar_delete,notion_update"
    mcp_allowed_origins: str = ""    # browser origins allowed to call it; Claude apps send none

    # --- Cloudflare Tunnel (optional): reach the dashboard from any browser, signed in with Cloudflare Access ---
    # Requests that come in through the tunnel must carry a valid Access token for this app, or they're refused.
    cf_access_team_domain: str = ""  # e.g. yourteam.cloudflareaccess.com
    cf_access_aud: str = ""          # the Access application's Application Audience (AUD) tag


@lru_cache
def get_settings() -> Settings:
    return Settings()


def local_today():
    """Today's date in the configured timezone (the container itself runs in UTC)."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    return datetime.now(ZoneInfo(get_settings().timezone)).date()


def local_stamp(ts: float) -> str:
    """A Unix time as "YYYY-MM-DD HH:MM" on the owner's clock (TIMEZONE), not the container's UTC."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    return datetime.fromtimestamp(ts, ZoneInfo(get_settings().timezone)).strftime("%Y-%m-%d %H:%M")


SYMBOLS = {"PHP": "₱", "USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥", "CNY": "¥", "INR": "₹", "KRW": "₩",
           "SGD": "S$", "AUD": "A$", "CAD": "C$", "NZD": "NZ$", "HKD": "HK$", "IDR": "Rp", "MYR": "RM", "THB": "฿",
           "VND": "₫"}


def owner() -> str:
    """How prompts refer to the person who owns this Noggin."""
    return get_settings().owner_name.strip() or "the user"


def currency_symbol() -> str:
    c = get_settings().currency.upper()
    return SYMBOLS.get(c, c + " ")


def money(amount: float | None, decimals: int = 0, sign: bool = False) -> str:
    """Format an amount in the configured currency, e.g. ₱1,250 or -$30."""
    if amount is None:
        return ""
    body = f"{abs(amount):,.{decimals}f}"
    prefix = "-" if amount < 0 else ("+" if sign and amount > 0 else "")
    return f"{prefix}{currency_symbol()}{body}"


def personalize(text: str) -> str:
    """Fill {owner} and {currency} in prompt templates (plain replace: prompts contain other braces)."""
    return text.replace("{owner}", owner()).replace("{currency}", f"{get_settings().currency.upper()} ({currency_symbol()})")


# Plain-word help for the Settings tab, one entry per setting: a name, what it does and when you'd
# change it, an example, and where to get it. Read by core/settings_page.py; see docs/plugins.md.
EXPLAIN = {
    "public_base_url": {
        "label": "Address of Noggin",
        "what": "The web address you type to open the dashboard. Google sends you back here after you sign in to "
                "your calendar. Change it when you reach Noggin some other way, such as through Tailscale or a domain.",
        "example": "http://192.168.1.20:8080 or https://kms.example.com",
    },
    "dashboard_url": {
        "label": "Where to go after signing in",
        "what": "The page your browser opens when a sign-in (such as Google Calendar) finishes. Usually the same as "
                "the address of Noggin.",
        "example": "https://kms.example.com",
    },
    "timezone": {
        "label": "Your time zone",
        "what": "Where you live, so \"today\", the morning brief, reminders and every scheduled time match your clock. "
                "Change it when you move or travel for a long time.",
        "example": "Asia/Manila, Europe/Berlin, America/New_York",
    },
    "owner_name": {
        "label": "Your name",
        "what": "What the brain calls you. Leave it empty and it says \"the user\".",
        "example": "Alex",
    },
    "currency": {
        "label": "Your currency",
        "what": "The money you use. Amounts in Money, bills and the brain's answers are shown in it.",
        "example": "PHP, USD, EUR",
    },
    "feedback_url": {
        "label": "Where feedback goes",
        "what": "The GitHub repository that Send feedback (under Status) opens a bug report, an idea or a "
                "question in. Change it only if you publish your own copy; leave it empty to hide the links.",
        "example": "https://github.com/pattitums/noggin-brain",
    },
    "locale": {
        "label": "Language and number format",
        "what": "How numbers and dates are written, and the language voice capture listens for. "
                "Pick your language and country.",
        "example": "en-PH, en-US, de-DE",
    },
    "space_name": {
        "label": "Name of your main space",
        "what": "What the first space is called in the space picker. You only see it once you add another space.",
        "example": "Personal",
    },
    "spaces": {
        "label": "Extra spaces",
        "what": "Separate areas with their own sources, memory and chats, such as one for work. Each space you add "
                "here gets its own copy of every setting. Leave it empty if you only need one.",
        "example": "Work",
    },
    "plugins": {
        "label": "Which features to turn on",
        "what": "\"all\" turns on every feature that is installed. To use only some, list them. "
                "Features you leave out disappear from the dashboard and the brain.",
        "example": "all, or calendar,notes,money,tasks",
    },
    "scheduler": {
        "label": "Run things on a schedule",
        "what": "Lets Noggin do things by itself at set times: the morning brief, bill reminders, nightly copies and "
                "backups. Turn it off only if another program runs those for you.",
    },
    "llm_provider": {
        "label": "AI service for the brain",
        "what": "Which company's AI answers you. \"anthropic\" uses Claude. \"openai_compat\" works with OpenAI and "
                "most other services that copy its format, including OpenRouter and LM Studio.",
        "example": "anthropic",
    },
    "llm_model": {
        "label": "Main AI model",
        "what": "The smartest model, used for hard jobs and as the last step when smaller models need help. "
                "Bigger models answer better but cost more and are slower.",
        "example": "claude-opus-5-6",
    },
    "llm_effort": {
        "label": "How hard the main model thinks",
        "what": "Higher effort gives more careful answers but takes longer and costs more. Medium suits most days. "
                "Only Claude models use it.",
        "example": "medium",
    },
    "anthropic_api_key": {
        "label": "Claude key",
        "what": "Lets Noggin use Claude. You pay Anthropic for what the brain uses.",
        "example": "sk-ant-api03-…",
        "get": "Sign in at console.anthropic.com, open API keys, press Create key and copy it. "
               "Add a payment method under Billing.",
    },
    "openai_compat_base_url": {
        "label": "Address of the other AI service",
        "what": "Only for the \"openai_compat\" AI service: where it lives on the internet or on your computer.",
        "example": "https://api.openai.com/v1, or http://host.docker.internal:11434/v1 for Ollama",
        "get": "The service's documentation lists it, often under \"API base URL\".",
    },
    "openai_compat_api_key": {
        "label": "Key for the other AI service",
        "what": "The key for the address above. Programs on your own computer, like Ollama and LM Studio, don't need one.",
        "example": "sk-…",
        "get": "From that service's website, usually under API keys.",
    },
    "llm_local_model": {
        "label": "Small AI model for easy jobs",
        "what": "A cheaper or free model that handles simple jobs, such as filing a capture, so you pay less. "
                "Leave it empty and every job uses the main model.",
        "example": "qwen3:8b (Ollama on your computer) or claude-haiku-5-5",
    },
    "llm_local_provider": {
        "label": "Where the small model runs",
        "what": "\"ollama\" runs it on your own computer for free. \"anthropic\" uses a small Claude with your Claude key. "
                "\"openai_compat\" uses another online service.",
        "example": "ollama",
    },
    "llm_local_url": {
        "label": "Address of the small model",
        "what": "Where Noggin finds the small model. For Ollama on the same Mac, keep the default.",
        "example": "http://host.docker.internal:11434",
    },
    "llm_local_api_key": {
        "label": "Key for the small model",
        "what": "Only needed when the small model runs on an online service (\"openai_compat\").",
        "get": "From that service's website, usually under API keys.",
    },
    "llm_local_effort": {
        "label": "How hard the small model thinks",
        "what": "Only for a small Claude model. Low is fast and cheap, which suits easy jobs.",
        "example": "low",
    },
    "llm_local_context": {
        "label": "Small model's memory size",
        "what": "How much text the small model can hold at once, in tokens (about 4 characters each). "
                "Raise it if it forgets the start of long jobs; lower it if your computer runs out of memory.",
        "example": "16384",
    },
    "llm_local_think": {
        "label": "Let the small model think first",
        "what": "Some models, like qwen3, think before answering. Type false to skip that and get faster replies. "
                "Leave it empty to use the model's own habit.",
        "example": "false",
    },
    "llm_local_vision": {
        "label": "Small model can read pictures",
        "what": "Turn on if your small model understands images. When it's off, photos go to the main model.",
    },
    "llm_local_timeout": {
        "label": "How long to wait for the small model",
        "what": "Seconds to wait for an answer before handing the job to a bigger model. "
                "Raise it if your computer is slow.",
        "example": "180",
    },
    "llm_routes": {
        "label": "Which model does which job",
        "what": "Moves a job to a different model. Each job is a name, =, and local, middle or frontier (the main model). "
                "Jobs include chat, capture, brief, routine and memory_suggest. Leave it empty to use the usual choices.",
        "example": "chat=local,capture=frontier",
    },
    "llm_middle_models": {
        "label": "In-between models",
        "what": "Models to try after the small one and before the main one, smallest first. "
                "A job moves up only when the smaller model can't manage.",
        "example": "claude-sonnet-5-6",
    },
    "llm_middle_effort": {
        "label": "How hard in-between models think",
        "what": "Only for Claude in-between models. Medium suits most jobs.",
        "example": "medium",
    },
    "llm_escalate_tool": {
        "label": "Smaller models can ask for help",
        "what": "When a smaller model isn't sure, it can pass the job to a bigger one. Turn off to stop that and "
                "save money, at the cost of some weaker answers.",
    },
    "brain_confirm_deletes": {
        "label": "Ask before deleting",
        "what": "The brain waits for your OK before it deletes anything. Leave it on unless you trust it fully.",
    },
    "brain_confirm_over": {
        "label": "Ask before many changes",
        "what": "When one reply would change more than this many things, the brain asks you first. 0 never asks.",
        "example": "5",
    },
    "brain_keep_images_days": {
        "label": "Keep captured photos (days)",
        "what": "How long Noggin keeps a photo you captured, so when you reply to that capture the brain can look at "
                "the photo again and fix what it filed. Older photos are deleted. 0 keeps none.",
        "example": "14",
    },
    "voice_url": {
        "label": "Speech-to-text server",
        "what": "Leave empty to let your browser turn speech into text. Fill in to send your voice to your own "
                "speech-to-text server instead (such as a local Whisper), so it never leaves your machines.",
        "example": "http://host.docker.internal:8000/v1",
        "get": "Run a Whisper server that speaks the OpenAI audio API (for example speaches or whisper.cpp's server) "
               "and put its address here, ending in /v1.",
    },
    "voice_model": {
        "label": "Speech-to-text model",
        "what": "The model name your speech-to-text server expects. Only used when the server above is set.",
        "example": "Systran/faster-whisper-small",
    },
    "voice_api_key": {
        "label": "Key for the speech-to-text server",
        "what": "Only for an online speech-to-text service. Leave empty for a server on your own machines.",
        "get": "From that service's website, usually under API keys.",
    },
    "voice_on_device_only": {
        "label": "Voice stays on the device",
        "what": "Turn on so the browser mic only works when the browser can turn speech into text on your phone or "
                "computer itself. When it can't, the mic button is hidden instead of sending your voice online.",
    },
    "embed_builtin": {
        "label": "Search by meaning, built in",
        "what": "Lets search find things by what they mean, not only the exact words (\"who does my taxes\" finds your "
                "accountant). It runs inside Noggin, free. Turn off to match words only and save memory.",
    },
    "embed_builtin_model": {
        "label": "Built-in search model",
        "what": "Which model the built-in search by meaning uses. The default understands about 100 languages. "
                "Change it only if you know you need another.",
        "example": "intfloat/multilingual-e5-small",
    },
    "embed_threads": {
        "label": "Processor share for search",
        "what": "How many processor cores the built-in search model may use. More is faster but leaves less for "
                "everything else.",
        "example": "2",
    },
    "embed_model": {
        "label": "Other search model",
        "what": "Use a search model from Ollama or an online service instead of the built-in one. "
                "Leave it empty to keep the built-in one.",
        "example": "embeddinggemma, or text-embedding-3-small",
    },
    "embed_provider": {
        "label": "Where the other search model runs",
        "what": "\"ollama\" on your computer, or \"openai_compat\" for an online service such as OpenAI or Voyage. "
                "Only used when you set another search model.",
        "example": "ollama",
    },
    "embed_url": {
        "label": "Address of the search model",
        "what": "Where to find the other search model. Leave it empty to use the small model's address (Ollama) or "
                "the other AI service's address.",
    },
    "embed_api_key": {
        "label": "Key for the search model",
        "what": "Only for an online search model. Leave it empty to use the other AI service's key.",
        "get": "From that service's website, usually under API keys.",
    },
    "embed_query_prefix": {
        "label": "Words before a search",
        "what": "Some search models work best with a fixed word before each question. "
                "The model's page says if it needs one; most don't.",
        "example": "query: ",
    },
    "embed_doc_prefix": {
        "label": "Words before each document",
        "what": "Like the words before a search, but for the notes and pages being searched.",
        "example": "passage: ",
    },
    "embed_min_score": {
        "label": "How close a match must be",
        "what": "From 0 to 1. Higher shows fewer but closer matches; lower shows more, some loosely related.",
        "example": "0.3",
    },
    "embed_timeout": {
        "label": "How long to wait for the search model",
        "what": "Seconds to wait before search falls back to matching words.",
        "example": "30",
    },
    "memory_suggest": {
        "label": "Suggest things to remember",
        "what": "After a chat goes quiet, the brain suggests facts worth keeping. You choose Keep or Skip in the Memory tab.",
    },
    "memory_suggest_idle": {
        "label": "Wait before suggesting",
        "what": "Minutes a chat must be quiet before the brain reads it for suggestions.",
        "example": "5",
    },
    "mcp_enabled": {
        "label": "Let Claude apps use your Noggin",
        "what": "Lets Claude Code, Claude Desktop and other MCP apps search and add to your Noggin while you chat there. "
                "Leave it off if you don't use it.",
    },
    "mcp_token": {
        "label": "Password for Claude apps",
        "what": "The password Claude apps use to connect. Leave it empty to use the dashboard password.",
        "get": "Make up a long random one, for example with a password manager.",
    },
    "mcp_tools": {
        "label": "What Claude apps may do",
        "what": "\"all\" offers every brain tool. To allow only some, list their names.",
        "example": "all, or recall,notes_search,calendar_list",
    },
    "mcp_exclude": {
        "label": "What Claude apps may not do",
        "what": "Tool names to hide from Claude apps, such as ones that delete or change things.",
        "example": "calendar_delete,notion_update",
    },
    "mcp_allowed_origins": {
        "label": "Websites allowed to connect",
        "what": "Only for web pages that call Noggin directly. Claude apps don't need anything here.",
        "example": "https://claude.ai",
    },
}
