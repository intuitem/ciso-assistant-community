"""
Django settings for ciso_assistant project.

CORS are not managed by backend, so CORS library is not used

if "POSTGRES_NAME" environment variable defined, the database engine is posgresql
and the other env variables are POSTGRES_USER, POSTGRES_PASSWORD, DB_HOST, DB_PORT
else it is sqlite, and no env variable is required

"""

from pathlib import Path
import hashlib
import os
import re
from dotenv import load_dotenv
from datetime import timedelta
import logging.config
import structlog
from django.core.exceptions import ImproperlyConfigured
from django.core.management.utils import get_random_secret_key
from . import meta
from .mailers import build_mailers, describe


# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(os.getenv("DJANGO_BASE_DIR", Path(__file__).resolve().parent.parent))
load_dotenv(BASE_DIR / ".meta")


VERSION = os.getenv("CISO_ASSISTANT_VERSION", "unset")
BUILD = os.getenv("CISO_ASSISTANT_BUILD", "unset")
SCHEMA_VERSION = meta.SCHEMA_VERSION

LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")
LOG_FORMAT = os.environ.get("LOG_FORMAT", "plain")
LOG_OUTFILE = os.environ.get("LOG_OUTFILE", "")
DB_LOG = os.environ.get("DB_LOG", "").lower() == "true"

CISO_ASSISTANT_URL = os.environ.get("CISO_ASSISTANT_URL", "http://localhost:5173")
FORCE_CREATE_ADMIN = os.environ.get("FORCE_CREATE_ADMIN", "False").lower() == "true"


def set_ciso_assistant_url(_, __, event_dict):
    event_dict["ciso_assistant_url"] = CISO_ASSISTANT_URL
    return event_dict


_SENSITIVE_QUERY_PARAMS = frozenset({"code", "token", "id_token", "access_token"})

_QUIET_PATHS = frozenset({"/api/health/"})


def quiet_healthcheck(_, __, event_dict):
    request = event_dict.get("request", "")
    if isinstance(request, str):
        for path in _QUIET_PATHS:
            if path in request:
                raise structlog.DropEvent
    return event_dict


def redact_sensitive_query_params(_, __, event_dict):
    request = event_dict.get("request")
    if not isinstance(request, str) or "?" not in request:
        return event_dict
    path, _, query_string = request.partition("?")
    from urllib.parse import parse_qsl, urlencode

    params = parse_qsl(query_string, keep_blank_values=True)
    redacted = [
        (k, "REDACTED") if k in _SENSITIVE_QUERY_PARAMS else (k, v) for k, v in params
    ]
    event_dict["request"] = f"{path}?{urlencode(redacted)}"
    return event_dict


# Evidence upload URLs and trust center personal links carry their credential in the path.
_UPLOAD_TOKEN_IN_PATH = re.compile(r"(/evidences/upload/|/public/access/)[^/?\s\"']+")


def _redact_upload_token(value):
    return _UPLOAD_TOKEN_IN_PATH.sub(r"\1REDACTED", value)


def redact_upload_tokens(_, __, event_dict):
    for key, value in event_dict.items():
        if isinstance(value, str):
            event_dict[key] = _redact_upload_token(value)
    return event_dict


class RedactUploadTokenFilter(logging.Filter):
    """Same redaction for plain stdlib records (e.g. django.request's
    "Gone: /api/evidences/upload/<token>/"), which bypass structlog's chain."""

    def filter(self, record):
        if isinstance(record.msg, str):
            try:
                message = record.getMessage()
            except Exception:
                return True
            if _UPLOAD_TOKEN_IN_PATH.search(message):
                record.msg, record.args = _redact_upload_token(message), ()
        return True


LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "json": {
            "()": structlog.stdlib.ProcessorFormatter,
            "processor": structlog.processors.JSONRenderer(),
        },
        "plain": {
            "()": structlog.stdlib.ProcessorFormatter,
            "processor": structlog.dev.ConsoleRenderer(),
        },
    },
    # Warning and above go to stderr, the rest to stdout, so systemd/journald
    # assigns error vs info priority correctly.
    "filters": {
        "redact_upload_token": {"()": RedactUploadTokenFilter},
        "below_warning": {
            "()": "django.utils.log.CallbackFilter",
            "callback": lambda record: record.levelno < logging.WARNING,
        },
    },
    "handlers": {
        "stdout": {
            "class": "logging.StreamHandler",
            "stream": "ext://sys.stdout",
            "formatter": LOG_FORMAT,
            "filters": ["redact_upload_token", "below_warning"],
        },
        "stderr": {
            "class": "logging.StreamHandler",
            "stream": "ext://sys.stderr",
            "level": "WARNING",
            "formatter": LOG_FORMAT,
            "filters": ["redact_upload_token"],
        },
    },
    "loggers": {
        "": {"handlers": ["stdout", "stderr"], "level": LOG_LEVEL},
        "httpx": {
            "handlers": ["stdout", "stderr"],
            "level": "WARNING",
            "propagate": False,
        },
        # Disable Django's default request logger — it logs full URLs including
        # sensitive OAuth2 query params (code, token). Request logging is already
        # handled by django_structlog with query-param redaction.
        "django.server": {"handlers": [], "propagate": False},
    },
}

if LOG_OUTFILE:
    LOGGING["handlers"]["file"] = {
        "level": LOG_LEVEL,
        "class": "logging.handlers.WatchedFileHandler",
        "filename": LOG_OUTFILE,
        "formatter": "json",
        "filters": ["redact_upload_token"],
    }
    LOGGING["loggers"][""]["handlers"].append("file")

structlog.configure(
    processors=[
        structlog.contextvars.merge_contextvars,
        quiet_healthcheck,
        redact_sensitive_query_params,
        set_ciso_assistant_url,
        structlog.stdlib.filter_by_level,
        structlog.processors.TimeStamper(fmt="iso"),  # ISO 8601 timestamps
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        # Include stack information in log entries
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        # After the positional arguments and the traceback are rendered, so a
        # path passed as a %s argument is redacted too.
        redact_upload_tokens,
        structlog.processors.UnicodeDecoder(),
        structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
    ],
    logger_factory=structlog.stdlib.LoggerFactory(),
    cache_logger_on_first_use=True,
)

logging.config.dictConfig(LOGGING)
# Keep the ids set by the proxy or client, so request logs can be joined with
# proxy logs and audit events (django-structlog ignores them by default since 11.0)
DJANGO_STRUCTLOG_TRUST_UPSTREAM_REQUEST_ID = True
DJANGO_STRUCTLOG_TRUST_UPSTREAM_CORRELATION_ID = True

logger = structlog.getLogger(__name__)

FEATURE_FLAGS = {}
MODULE_PATHS = {}
ROUTES = {}
MODULES = {}
# Dotted paths to callables run after a backup is restored: each returns an
# error key to reject the restored data (rolled back, 400) or None to accept it.
BACKUP_RESTORE_VALIDATORS = []
# Dotted paths of the callables telling whether trust center visitors can request documents.
DOCUMENT_ACCESS_HANDLERS = []
# Dotted paths to modules adding to the instance status: each provides
# status_fields() -> list of (key, value) appended to the `status` command line,
# and update_metrics() setting its own Prometheus gauges.
INSTANCE_STATUS_EXTENSIONS = []

logger.info("BASE_DIR: %s", BASE_DIR)
logger.info("VERSION: %s", VERSION)
logger.info("BUILD: %s", BUILD)
logger.info("SCHEMA_VERSION: %s", SCHEMA_VERSION)

# TODO: multiple paths are explicit, it should use path join to be more generic

# Quick-start development settings - unsuitable for production
# See https://docs.djangoproject.com/en/4.2/howto/deployment/checklist/

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", get_random_secret_key())

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = os.environ.get("DJANGO_DEBUG", "False").lower() in ("true", "1", "yes")
MAIL_DEBUG = os.environ.get("MAIL_DEBUG", "False").lower() in ("true", "1", "yes")

# SECURITY WARNING: Sensitive operations, such as excel file processing, can run in a sandbox.
# The sandbox is disabled by default; set ENABLE_SANDBOX=true to enable bubblewrap isolation.
# Chat/AI assistant module. Disabled by default to avoid disruption on SaaS.
# Set ENABLE_CHAT=true to expose the chat feature flag, enable signals, and serve chat API.
# The chat Django app stays in INSTALLED_APPS regardless (for migrations), but is dormant.
ENABLE_CHAT = os.environ.get("ENABLE_CHAT", "False").strip().lower() in (
    "true",
    "1",
    "yes",
)
logger.info("ENABLE_CHAT: %s", ENABLE_CHAT)

# Infrastructure configuration management. Disabled by default.
# When ENABLE_INFRA_CONFIG_MANAGEMENT=true, admins can manage infrastructure
# configuration settings (e.g. the list of IPs/CIDRs allowed to reach the backend)
# from the settings UI, and an unauthenticated /infra-config/ endpoint exposes
# those settings for the infrastructure layer to consume (same pattern as
# EXPOSE_METRICS — must never be reachable publicly).
ENABLE_INFRA_CONFIG_MANAGEMENT = os.environ.get(
    "ENABLE_INFRA_CONFIG_MANAGEMENT", "False"
).strip().lower() in (
    "true",
    "1",
    "yes",
)
logger.info("ENABLE_INFRA_CONFIG_MANAGEMENT: %s", ENABLE_INFRA_CONFIG_MANAGEMENT)

# Questionnaire Autopilot — tunable thresholds. Defaults match the values
# the feature was developed against; override via env when tuning a
# specific deployment without redeploying. See chat/questionnaire.py.
QUESTIONNAIRE_RETRY_THRESHOLD = float(
    os.environ.get("QUESTIONNAIRE_RETRY_THRESHOLD", "0.7")
)
QUESTIONNAIRE_AUTO_ACCEPT_THRESHOLD = float(
    os.environ.get("QUESTIONNAIRE_AUTO_ACCEPT_THRESHOLD", "0.85")
)
QUESTIONNAIRE_PER_QUESTION_TIMEOUT_SEC = int(
    os.environ.get("QUESTIONNAIRE_PER_QUESTION_TIMEOUT_SEC", "90")
)
QUESTIONNAIRE_FAST_MODE_DEFAULT_CONFIDENCE = float(
    os.environ.get("QUESTIONNAIRE_FAST_MODE_DEFAULT_CONFIDENCE", "0.5")
)
logger.info(
    "QUESTIONNAIRE thresholds: retry=%.2f auto_accept=%.2f fast_default=%.2f "
    "timeout=%ds",
    QUESTIONNAIRE_RETRY_THRESHOLD,
    QUESTIONNAIRE_AUTO_ACCEPT_THRESHOLD,
    QUESTIONNAIRE_FAST_MODE_DEFAULT_CONFIDENCE,
    QUESTIONNAIRE_PER_QUESTION_TIMEOUT_SEC,
)

ENABLE_SANDBOX = os.environ.get(
    "ENABLE_SANDBOX",
    "False",
).strip().lower() in ("true", "1", "yes")

LIBRARY_COMPATIBILITY_MODES = [0, 1, 2, 3]

logger.info("DEBUG mode: %s", DEBUG)
logger.info("ENABLE_SANDBOX: %s", ENABLE_SANDBOX)
logger.info("CISO_ASSISTANT_URL: %s", CISO_ASSISTANT_URL)
# ALLOWED_HOSTS should contain the backend address
ALLOWED_HOSTS = os.environ.get(
    "ALLOWED_HOSTS", "localhost,127.0.0.1,host.docker.internal"
).split(",")
logger.info("ALLOWED_HOSTS: %s", ALLOWED_HOSTS)
CSRF_TRUSTED_ORIGINS = [CISO_ASSISTANT_URL]
LOCAL_STORAGE_DIRECTORY = os.environ.get(
    "LOCAL_STORAGE_DIRECTORY", BASE_DIR / "db/attachments"
)

EXPOSE_METRICS = os.environ.get("EXPOSE_METRICS", "False").strip().lower() in (
    "true",
    "1",
    "yes",
)
logger.info("EXPOSE_METRICS: %s", EXPOSE_METRICS)

ATTACHMENT_MAX_SIZE_MB = os.environ.get("ATTACHMENT_MAX_SIZE_MB", 50)
# Total size of the files in one framework-report evidence zip; 0 disables the cap.
EVIDENCE_EXPORT_MAX_SIZE_MB = int(os.environ.get("EVIDENCE_EXPORT_MAX_SIZE_MB", 2048))

# Workflow engine ceilings: rows one read returns, and items one loop iterates.
# Every extra row is memory in the run context; every extra item is a token and
# an action execution, so raise them deliberately.
WORKFLOW_READ_MAX_LIMIT = int(os.environ.get("WORKFLOW_READ_MAX_LIMIT", 500))
WORKFLOW_LOOP_MAX_ITEMS = int(os.environ.get("WORKFLOW_LOOP_MAX_ITEMS", 500))
WORKFLOW_LOOP_MAX_PAGES = int(os.environ.get("WORKFLOW_LOOP_MAX_PAGES", 20))
WORKFLOW_NODE_OUTPUT_MAX_ITEMS = int(
    os.environ.get("WORKFLOW_NODE_OUTPUT_MAX_ITEMS", 10_000)
)
WORKFLOW_NODE_OUTPUT_BUDGET = int(
    os.environ.get("WORKFLOW_NODE_OUTPUT_BUDGET", 5_000_000)
)

# The timeout is the safety net for a provider that stopped answering; it has to
# outlast the token ceiling, or it fires first and reports a dead provider
# instead of a long answer (a local model runs around 30 tokens/second).
#
# The ceiling is unset on purpose: it would otherwise reach chat and the
# questionnaire, which are bounded by the conversation. Unattended callers ask
# for their own. Set it to bound every call in a deployment.
LLM_REQUEST_TIMEOUT = float(os.environ.get("LLM_REQUEST_TIMEOUT", 120))
LLM_MAX_OUTPUT_TOKENS = (
    int(value) if (value := os.environ.get("LLM_MAX_OUTPUT_TOKENS")) else None
)

USE_S3 = os.getenv("USE_S3", "False").lower() in ("true", "1", "yes")
USE_AZURE = os.getenv("USE_AZURE", "False").lower() in ("true", "1", "yes")

if USE_S3 and USE_AZURE:
    raise ImproperlyConfigured(
        "Both USE_S3 and USE_AZURE are enabled. Please configure only one storage backend."
    )

if USE_S3:
    STORAGES = {
        "default": {
            "BACKEND": "storages.backends.s3boto3.S3Boto3Storage",
        },
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
        },
    }

    AWS_ACCESS_KEY_ID = os.getenv("AWS_ACCESS_KEY_ID")
    AWS_SECRET_ACCESS_KEY = os.getenv("AWS_SECRET_ACCESS_KEY")
    AWS_STORAGE_BUCKET_NAME = os.getenv(
        "AWS_STORAGE_BUCKET_NAME", "ciso-assistant-bucket"
    )
    AWS_S3_ENDPOINT_URL = os.getenv("AWS_S3_ENDPOINT_URL")
    AWS_S3_REGION_NAME = os.getenv("AWS_S3_REGION_NAME")

    # Support for AWS IRSA (IAM Roles for Service Accounts) via web identity token
    AWS_WEB_IDENTITY_TOKEN_FILE = os.getenv("AWS_WEB_IDENTITY_TOKEN_FILE")
    AWS_ROLE_ARN = os.getenv("AWS_ROLE_ARN")

    # Check if using explicit credentials (access key) or IRSA (web identity token)
    using_access_key = AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY
    using_irsa = AWS_WEB_IDENTITY_TOKEN_FILE and AWS_ROLE_ARN

    if using_access_key and using_irsa:
        raise ImproperlyConfigured(
            "Ambiguous AWS credentials configuration. Both static access keys "
            "(AWS_ACCESS_KEY_ID/AWS_SECRET_ACCESS_KEY) and IRSA credentials "
            "(AWS_WEB_IDENTITY_TOKEN_FILE/AWS_ROLE_ARN) are set. "
            "Please configure only one authentication method."
        )

    if AWS_ACCESS_KEY_ID and not AWS_SECRET_ACCESS_KEY:
        raise ImproperlyConfigured(
            "AWS_ACCESS_KEY_ID is set but AWS_SECRET_ACCESS_KEY is missing."
        )
    if AWS_SECRET_ACCESS_KEY and not AWS_ACCESS_KEY_ID:
        raise ImproperlyConfigured(
            "AWS_SECRET_ACCESS_KEY is set but AWS_ACCESS_KEY_ID is missing."
        )
    if AWS_WEB_IDENTITY_TOKEN_FILE and not AWS_ROLE_ARN:
        raise ImproperlyConfigured(
            "AWS_WEB_IDENTITY_TOKEN_FILE is set but AWS_ROLE_ARN is missing."
        )
    if AWS_ROLE_ARN and not AWS_WEB_IDENTITY_TOKEN_FILE:
        raise ImproperlyConfigured(
            "AWS_ROLE_ARN is set but AWS_WEB_IDENTITY_TOKEN_FILE is missing."
        )

    if not using_access_key and not using_irsa:
        raise ImproperlyConfigured(
            "AWS credentials not configured. Either set AWS_ACCESS_KEY_ID and "
            "AWS_SECRET_ACCESS_KEY for explicit credentials, or AWS_WEB_IDENTITY_TOKEN_FILE "
            "and AWS_ROLE_ARN for IRSA (IAM Roles for Service Accounts)."
        )

    if using_irsa:
        logger.info("Using AWS IRSA (Web Identity Token) for S3 authentication")
        logger.info("AWS_ROLE_ARN: %s", AWS_ROLE_ARN)
        # Setting to None so django-storages passes None to boto3, which then
        # falls through to the credential chain and picks up IRSA web identity.
        AWS_ACCESS_KEY_ID = None
        AWS_SECRET_ACCESS_KEY = None
    else:
        logger.info("Using AWS Access Key for S3 authentication")

    logger.info("AWS_STORAGE_BUCKET_NAME: %s", AWS_STORAGE_BUCKET_NAME)
    if AWS_S3_ENDPOINT_URL:
        logger.info("AWS_S3_ENDPOINT_URL: %s", AWS_S3_ENDPOINT_URL)
    if AWS_S3_REGION_NAME:
        logger.info("AWS_S3_REGION_NAME: %s", AWS_S3_REGION_NAME)

    AWS_LOCATION = os.getenv("AWS_LOCATION", "")
    AWS_S3_FILE_OVERWRITE = False

elif USE_AZURE:
    STORAGES = {
        "default": {
            "BACKEND": "storages.backends.azure_storage.AzureStorage",
        },
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
        },
    }

    AZURE_ACCOUNT_NAME = os.getenv("AZURE_ACCOUNT_NAME")
    AZURE_ACCOUNT_KEY = os.getenv("AZURE_ACCOUNT_KEY")
    AZURE_CONNECTION_STRING = os.getenv("AZURE_CONNECTION_STRING")
    AZURE_CONTAINER = os.getenv("AZURE_CONTAINER", "ciso-assistant-container")
    AZURE_CUSTOM_DOMAIN = os.getenv("AZURE_CUSTOM_DOMAIN")

    using_managed_identity = os.getenv(
        "AZURE_USE_MANAGED_IDENTITY", "False"
    ).lower() in (
        "true",
        "1",
        "yes",
    )

    # Managed Identity uses AZURE_ACCOUNT_NAME without a key by design, so only
    # enforce the name+key pairing when Managed Identity is not requested.
    if not using_managed_identity and bool(AZURE_ACCOUNT_NAME) != bool(
        AZURE_ACCOUNT_KEY
    ):
        missing = (
            "AZURE_ACCOUNT_NAME" if not AZURE_ACCOUNT_NAME else "AZURE_ACCOUNT_KEY"
        )
        present = (
            "AZURE_ACCOUNT_KEY" if not AZURE_ACCOUNT_NAME else "AZURE_ACCOUNT_NAME"
        )
        raise ImproperlyConfigured(
            f"{present} is set but {missing} is missing. "
            "Both AZURE_ACCOUNT_NAME and AZURE_ACCOUNT_KEY are required for Account Key authentication."
        )

    using_account_key = bool(AZURE_ACCOUNT_NAME and AZURE_ACCOUNT_KEY)
    using_connection_string = bool(AZURE_CONNECTION_STRING)

    active_auth_methods = sum(
        [using_account_key, using_connection_string, using_managed_identity]
    )

    if active_auth_methods > 1:
        raise ImproperlyConfigured(
            "Ambiguous Azure credentials configuration. Please configure only one "
            "authentication method: Account Key (AZURE_ACCOUNT_NAME + AZURE_ACCOUNT_KEY), "
            "Connection String (AZURE_CONNECTION_STRING), or "
            "Managed Identity (AZURE_USE_MANAGED_IDENTITY=True)."
        )

    if active_auth_methods == 0:
        raise ImproperlyConfigured(
            "Azure credentials not configured. Either set AZURE_ACCOUNT_NAME and "
            "AZURE_ACCOUNT_KEY for Account Key authentication, AZURE_CONNECTION_STRING "
            "for Connection String authentication, or AZURE_USE_MANAGED_IDENTITY=True "
            "for Managed Identity authentication."
        )

    if using_account_key:
        logger.info("Using Azure Account Key for Blob Storage authentication")

    elif using_connection_string:
        logger.info("Using Azure Connection String for Blob Storage authentication")

    else:
        if not AZURE_ACCOUNT_NAME:
            raise ImproperlyConfigured(
                "AZURE_ACCOUNT_NAME is required when using Managed Identity "
                "(AZURE_USE_MANAGED_IDENTITY=True)."
            )
        logger.info("Using Azure Managed Identity for Blob Storage authentication")
        from azure.identity import ManagedIdentityCredential

        AZURE_TOKEN_CREDENTIAL = ManagedIdentityCredential()
        # Clear key/connection string so django-storages uses the token credential only
        AZURE_ACCOUNT_KEY = None
        AZURE_CONNECTION_STRING = None

    logger.info("AZURE_CONTAINER: %s", AZURE_CONTAINER)
    if AZURE_ACCOUNT_NAME:
        logger.info("AZURE_ACCOUNT_NAME: %s", AZURE_ACCOUNT_NAME)
    if AZURE_CUSTOM_DOMAIN:
        logger.info("AZURE_CUSTOM_DOMAIN: %s", AZURE_CUSTOM_DOMAIN)

    AZURE_LOCATION = os.getenv("AZURE_LOCATION", "")
    AZURE_OVERWRITE_FILES = False

else:
    MEDIA_ROOT = LOCAL_STORAGE_DIRECTORY
    MEDIA_URL = ""

PAGINATE_BY = int(os.environ.get("PAGINATE_BY", default=5000))
# Ceiling we intend to converge on; requests above it are logged, not clamped.
PAGINATE_TARGET_MAX = 200
# Held at 5000: connector <= 1.0.2 truncates silently below it, 1.1.0 fixes that,
# so the gate is adoption. Plan: product-docs/configuration/settings/api-pagination.md.
PAGINATE_MAX = int(os.environ.get("PAGINATE_MAX", default=max(5000, PAGINATE_BY)))
PAGINATE_BY = min(PAGINATE_BY, PAGINATE_MAX)
if PAGINATE_BY < 1 or PAGINATE_MAX < 1:
    raise ImproperlyConfigured(
        f"PAGINATE_BY and PAGINATE_MAX must be >= 1 "
        f"(got PAGINATE_BY={PAGINATE_BY}, PAGINATE_MAX={PAGINATE_MAX})"
    )

# Application definition

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.forms",
    "django_structlog",
    "auditlog",
    "iam",
    "sec_intel",
    "threat_modeling",
    "global_settings",
    "pmbok",
    "ebios_rm",
    "tprm",
    "privacy",
    "resilience",
    "automation",
    "crq",
    "custom_fields",
    "metrology",
    "chat",
    "doc_management",
    "portals",
    "core",
    "notifications",
    "cal",
    "django_filters",
    "library",
    "serdes",
    "data_wizard",
    "integrations",
    "webhooks",
    "rest_framework",
    "knox",
    "drf_spectacular",
    "allauth",
    "allauth.account",
    "allauth.headless",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.saml",
    "allauth.socialaccount.providers.openid_connect",
    "allauth.mfa",
    "allauth.idp.oidc",
    "huey.contrib.djhuey",
    "storages",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "core.custom_middleware.OAuthPopupCOOPMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django_structlog.middlewares.RequestMiddleware",
    "iam.mcp_tokens.MCPTokenMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # Wraps AuditlogMiddleware: see its docstring.
    "automation.workflows.middleware.InlineWorkflowRunsMiddleware",
    "core.custom_middleware.AuditlogMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "core.focus_middleware.FocusModeMiddleware",
]
ROOT_URLCONF = "ciso_assistant.urls"
# we leave these for the API UI tools - even if Django templates and Admin are not used anymore
LOGIN_REDIRECT_URL = "/api"
LOGOUT_REDIRECT_URL = "/api"

AUTH_TOKEN_TTL = int(
    os.environ.get("AUTH_TOKEN_TTL", default=60 * 60)
)  # defaults to 60 minutes
AUTH_TOKEN_AUTO_REFRESH = os.environ.get(
    "AUTH_TOKEN_AUTO_REFRESH", default="True"
).lower() in ("true", "1", "yes")  # prevents token from expiring while user is active
AUTH_TOKEN_AUTO_REFRESH_MAX_TTL = (
    int(os.environ.get("AUTH_TOKEN_AUTO_REFRESH_MAX_TTL", default=60 * 60 * 10)) or None
)  # absolute timeout for auto-refresh, defaults to 10 hours. token expires after this time even if the user is active


CISO_ASSISTANT_SUPERUSER_EMAIL = os.environ.get("CISO_ASSISTANT_SUPERUSER_EMAIL")
logger.info("CISO_ASSISTANT_SUPERUSER_EMAIL: %s", CISO_ASSISTANT_SUPERUSER_EMAIL)
logger.info("FORCE_CREATE_ADMIN: %s", FORCE_CREATE_ADMIN)
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL")
logger.info("DEFAULT_FROM_EMAIL: %s", DEFAULT_FROM_EMAIL)

# Outgoing mail. The EMAIL_* environment variables are the operator interface
# and keep their names; they feed Django's MAILERS, tried in order by
# core.mailer (primary, then the _RESCUE server). Django's own EMAIL_* settings
# are deprecated in 6.1 and not defined here.
EMAIL_FORCE_TLS_1_2 = os.environ.get("EMAIL_FORCE_TLS_1_2", "False").lower() in (
    "true",
    "1",
    "yes",
)
logger.info("EMAIL_FORCE_TLS_1_2: %s", EMAIL_FORCE_TLS_1_2)
MAILERS = build_mailers(os.environ, mail_debug=MAIL_DEBUG)
# Lets administrators configure the mailers in the app (custom-mailer-settings
# ADR). Off by default; set per hosted instance at our discretion.
ENABLE_CUSTOM_MAILER = os.environ.get("ENABLE_CUSTOM_MAILER", "False").lower() in (
    "true",
    "1",
    "yes",
)
logger.info("ENABLE_CUSTOM_MAILER: %s", ENABLE_CUSTOM_MAILER)
for _line in describe(MAILERS):
    logger.info(_line)
if not MAILERS:
    logger.info("no mailer configured (EMAIL_HOST unset): mailing is disabled")
# An empty MAILERS is the supported "mailing off" state; Django would otherwise
# warn about the missing "default" entry on every check and migrate.
SILENCED_SYSTEM_CHECKS = ["mail.W001"]

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "iam.authentication.KnoxTokenAuthentication",
        "iam.authentication.OIDCServiceAccountAuthentication",
        "iam.authentication.FederatedServiceAccountAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
        "core.permissions.RBACPermissions",
    ],
    "DEFAULT_FILTER_CLASSES": ["django_filters.rest_framework.DjangoFilterBackend"],
    "DEFAULT_PAGINATION_CLASS": "core.pagination.CustomLimitOffsetPagination",
    "PAGE_SIZE": PAGINATE_BY,
    "DEFAULT_SCHEMA_CLASS": "ciso_assistant.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "core.helpers.handle",
}

REST_KNOX = {
    "SECURE_HASH_ALGORITHM": "hashlib.sha512",
    "AUTH_TOKEN_CHARACTER_LENGTH": 64,
    "TOKEN_TTL": timedelta(seconds=AUTH_TOKEN_TTL),
    "TOKEN_LIMIT_PER_USER": None,
    "AUTO_REFRESH": AUTH_TOKEN_AUTO_REFRESH,
    "AUTO_REFRESH_MAX_TTL": timedelta(seconds=(AUTH_TOKEN_AUTO_REFRESH_MAX_TTL or 0))
    or None,
    "MIN_REFRESH_INTERVAL": 60,
}

KNOX_TOKEN_MODEL = "knox.AuthToken"

# Empty outside of debug mode so that allauth middleware does not raise an error
STATIC_URL = ""

if DEBUG:
    REST_FRAMEWORK["DEFAULT_RENDERER_CLASSES"].append(
        "rest_framework.renderers.BrowsableAPIRenderer"
    )
    # Add session authentication to allow using the browsable API
    REST_FRAMEWORK["DEFAULT_AUTHENTICATION_CLASSES"].append(
        "rest_framework.authentication.SessionAuthentication"
    )

    INSTALLED_APPS.append("django.contrib.staticfiles")
    STATIC_URL = "/static/"
    STATIC_ROOT = BASE_DIR / "static"

    INTERNAL_IPS = [
        "127.0.0.1",
    ]

    DEBUG_TOOLBAR_CONFIG = {
        "SHOW_TOOLBAR_CALLBACK": lambda request: True,
    }

    if DB_LOG:
        LOGGING["loggers"]["django.db.backends"] = {
            "handlers": ["stdout", "stderr"],
            "level": "DEBUG",
            "propagate": False,
        }
        MIDDLEWARE += ["querycount.middleware.QueryCountMiddleware"]


TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]
FORM_RENDERER = "django.forms.renderers.TemplatesSetting"

WSGI_APPLICATION = "ciso_assistant.wsgi.application"

AUTH_USER_MODEL = "iam.User"

# Password validation
# https://docs.djangoproject.com/en/4.2/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

# Internationalization
# https://docs.djangoproject.com/en/4.2/topics/i18n/

LANGUAGE_CODE = "en"

TIME_ZONE = "UTC"

USE_I18N = True

USE_TZ = True

LANGUAGES = [
    ("en", "English"),
    ("fr", "French"),
    ("es", "Spanish"),
    ("de", "German"),
    ("it", "Italian"),
    ("nl", "Dutch"),
    ("pl", "Polish"),
    ("pt", "Portuguese"),
    ("ar", "Arabic"),
    ("ro", "Romanian"),
    ("hi", "Hindi"),
    ("ur", "Urdu"),
    ("cs", "Czech"),
    ("sv", "Swedish"),
    ("id", "Indonesian"),
    ("da", "Danish"),
    ("hu", "Hungarian"),
    ("uk", "Ukrainian"),
    ("el", "Greek"),
    ("tr", "Turkish"),
    ("hr", "Croatian"),
    ("zh", "Chinese (Simplified)"),
    ("lt", "Lithuanian"),
    ("ko", "Korean"),
    ("et", "Estonian"),
    ("sk", "Slovak"),
    ("sl", "Slovenian"),
    ("nb", "Norwegian Bokmål"),
]

PROJECT_PATH = os.path.dirname(os.path.abspath(__file__))

LOCALE_PATHS = (os.path.join(PROJECT_PATH, "../locale"),)


# Default primary key field type
# https://docs.djangoproject.com/en/4.2/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Database
# https://docs.djangoproject.com/en/4.2/ref/settings/#databases

# SQLIte file can be changed, useful for tests
SQLITE_FILE = os.environ.get("SQLITE_FILE", BASE_DIR / "db/ciso-assistant.sqlite3")
LIBRARIES_PATH = library_path = BASE_DIR / "library/libraries"

if "POSTGRES_NAME" in os.environ:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ["POSTGRES_NAME"],
            "USER": os.environ["POSTGRES_USER"],
            "PASSWORD": os.environ["POSTGRES_PASSWORD"],
            "HOST": os.environ["DB_HOST"],
            "PORT": os.environ.get("DB_PORT", "5432"),
            "CONN_MAX_AGE": os.environ.get("CONN_MAX_AGE", 300),
        }
    }
    # Allow for SSL connections to PostgreSQL databases that require it
    if "POSTGRES_SSL_MODE" in os.environ:
        DATABASES["default"].setdefault("OPTIONS", {})["sslmode"] = os.environ[
            "POSTGRES_SSL_MODE"
        ]
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": SQLITE_FILE,
            "TEST": {
                "NAME": BASE_DIR / "db" / "test_ciso-assistant.sqlite3",
            },
            "OPTIONS": {
                "timeout": 120,
                "transaction_mode": "IMMEDIATE",
                "init_command": """
                PRAGMA journal_mode=WAL;
                PRAGMA synchronous=NORMAL;
                PRAGMA mmap_size=134217728;
                PRAGMA journal_size_limit=27103364;
                PRAGMA cache_size=2000;
            """,
            },
        }
    }
    logger.info("SQLITE_FILE: %s", SQLITE_FILE)

# Optional shared cache. Without it, each gunicorn worker keeps its own
# in-memory cache: rate limits count per worker and cached values (feature
# flags) reach the other workers only when they expire.
ENABLE_MEMCACHED = os.environ.get("ENABLE_MEMCACHED", "False").lower() in (
    "true",
    "1",
    "yes",
)

# A unix socket by default: memcached then has no network listener at all, so
# no outbound request of the backend (webhook, SIEM, LLM URL...) can reach it.
# Anything that can write to memcached can run code in the backend (values are
# pickled). The path must be absolute: pymemcache reads a relative one as a host.
MEMCACHED_LOCATION = os.environ.get(
    "MEMCACHED_LOCATION", "unix:/run/memcached/memcached.sock"
)


def _memcached_key(key, key_prefix, version):
    # Django's default key, hashed when memcached would refuse it: longer than
    # 250 characters, or with spaces, control or non-ASCII characters. allauth's
    # SAML metadata key, for example, holds the metadata URL and the entity ID.
    full_key = f"{key_prefix}:{version}:{key}"
    if len(full_key) <= 250 and all(32 < ord(char) < 127 for char in full_key):
        return full_key
    digest = hashlib.sha256(full_key.encode()).hexdigest()
    return f"{key_prefix}:{version}:sha256:{digest}"


def _memcached_cache(location):
    return {
        "BACKEND": "django.core.cache.backends.memcached.PyMemcacheCache",
        "LOCATION": location,
        "KEY_FUNCTION": _memcached_key,
        # If memcached is down or stuck, reads miss, writes are dropped and
        # add() fails, instead of raising, so the app keeps working without it.
        # Login rate limiting fails closed: allauth refuses a login when its
        # add() lock fails, so logins are refused until memcached is back.
        "OPTIONS": {
            "ignore_exc": True,
            "dead_timeout": 5,  # retry a dead memcached after 5 s, not 60
            "connect_timeout": 0.5,
            "timeout": 0.5,
        },
    }


logger.info("ENABLE_MEMCACHED: %s", ENABLE_MEMCACHED)
if ENABLE_MEMCACHED:
    logger.info("MEMCACHED_LOCATION: %s", MEMCACHED_LOCATION)
    CACHES = {"default": _memcached_cache(MEMCACHED_LOCATION)}

logger.info("DATABASE ENGINE: %s", DATABASES["default"]["ENGINE"])

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.BCryptSHA256PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]

SPECTACULAR_SETTINGS = {
    "TITLE": "CISO Assistant API",
    "DESCRIPTION": (
        "Automate your GRC work with the CISO Assistant REST API.\n\n"
        "- **Authentication**: send a personal access token, created from your "
        "user profile, as `Authorization: Token <PAT>`.\n"
        "- **Pagination**: list endpoints take `limit` and `offset`.\n"
        "- **Filters**: date and number filters take the suffixes `__gt`, `__gte`, "
        "`__lt`, `__lte` and `__isnull` (e.g. `created_at__date__gte=2026-01-01`).\n"
        "- **Sparse fields**: `?fields=a,b,c` trims a GET response to those fields."
    ),
    "VERSION": VERSION,
    "SERVE_INCLUDE_SCHEMA": False,
    # serdes routes live outside /api/, which would collapse every tag to "api"
    "SCHEMA_PATH_PREFIX": r"/api/",
    "POSTPROCESSING_HOOKS": [
        "drf_spectacular.hooks.postprocess_schema_enums",
        "ciso_assistant.openapi.split_namespace_tags",
    ],
    # Redoc 3 ships an ES module bundle that drf-spectacular's template cannot load
    "REDOC_DIST": "https://cdn.jsdelivr.net/npm/redoc@2",
    # OTHER SETTINGS
}

# SSO with allauth

ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*", "password2*"]

# It is used to reauthenticate the user when they are performing sensitive operations. E.g. enabling/disabling MFA.
ACCOUNT_REAUTHENTICATION_TIMEOUT = 2 * 60 * 60  # 2 hours
ACCOUNT_REAUTHENTICATION_METHODS = ("password", "mfa")

# Login rate limits, adjustable on the backend container. A value is a
# comma-separated list of "amount/period/per" rules: period is s, m, h or d,
# optionally preceded by a number (5m = 5 minutes), and per is "ip" (the
# default) or, for failed logins only, "key" (the email being logged in to).
# An empty value turns that limit off. A malformed one stops the backend here
# instead of failing every login.
_LOGIN_RATE_RULE = re.compile(
    r"[1-9][0-9]*/(?:[0-9]+(?:\.[0-9]+)?)?[smhd](?:/([a-z]+))?"
)


def _login_rate_limit(*, variable: str, default: str, allowed_per: set[str]) -> str:
    value = os.environ.get(variable, default).strip()
    if not value:
        return value
    for rule in value.split(","):
        match = _LOGIN_RATE_RULE.fullmatch(rule.strip())
        if not match or (match.group(1) or "ip") not in allowed_per:
            raise ImproperlyConfigured(
                f"{variable}: invalid rule {rule.strip()!r}. Use amount/period/per, "
                f"for example 10/m/ip, with per one of: {', '.join(sorted(allowed_per))}. "
                "Leave the value empty to turn the limit off."
            )
    return value


def _login_rate_limits() -> dict[str, str]:
    return {
        # Every login attempt. Above it, allauth answers a bare 429.
        "login": _login_rate_limit(
            variable="LOGIN_RATE_LIMIT", default="30/m/ip", allowed_per={"ip"}
        ),
        # Failed logins, per IP and per email ("key"). The per-email rule locks
        # the account, even for the right password, until the period ends.
        "login_failed": _login_rate_limit(
            variable="LOGIN_FAILED_RATE_LIMIT",
            default="10/m/ip,5/5m/key",
            allowed_per={"ip", "key"},
        ),
    }


# allauth keeps its own defaults for the other actions (password reset...).
ACCOUNT_RATE_LIMITS = _login_rate_limits()

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Password logins run allauth's own AccountAdapter.authenticate; this backend
# only adds the local-login rule (User.is_local).
AUTHENTICATION_BACKENDS = ["iam.auth_backends.LocalLoginBackend"]
ACCOUNT_ADAPTER = "iam.adapter.AccountAdapter"
SOCIALACCOUNT_ADAPTER = "iam.adapter.SocialAccountAdapter"

SOCIALACCOUNT_EMAIL_AUTHENTICATION = True
SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT = True

HEADLESS_ONLY = True

HEADLESS_TOKEN_STRATEGY = "iam.utils.KnoxTokenStrategy"

HEADLESS_FRONTEND_URLS = {
    "socialaccount_login_error": CISO_ASSISTANT_URL + "/login",
}

ACCOUNT_LOGOUT_REDIRECT_URL = CISO_ASSISTANT_URL + "/login"

SOCIALACCOUNT_PROVIDERS = {
    "saml": {
        "EMAIL_AUTHENTICATION": True,
        "VERIFIED_EMAIL": True,
    },
}

# Signs id_tokens/jwks only, access tokens stay opaque (default format).
IDP_OIDC_PRIVATE_KEY = os.environ.get("IDP_OIDC_PRIVATE_KEY", "")
if not IDP_OIDC_PRIVATE_KEY:
    _idp_oidc_key_path = Path(
        os.environ.get(
            "IDP_OIDC_PRIVATE_KEY_FILE", BASE_DIR / "db" / "idp_oidc_private_key.pem"
        )
    )
    if _idp_oidc_key_path.exists():
        IDP_OIDC_PRIVATE_KEY = _idp_oidc_key_path.read_text()
    else:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        _idp_oidc_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        IDP_OIDC_PRIVATE_KEY = _idp_oidc_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode()
        try:
            _idp_oidc_key_path.parent.mkdir(parents=True, exist_ok=True)
            _idp_oidc_key_path.touch(mode=0o600)
            _idp_oidc_key_path.write_text(IDP_OIDC_PRIVATE_KEY)
        except OSError as exc:
            # in-memory key: rotates on restart, differs between processes
            logger.warning(
                "could not persist the OIDC signing key, keeping it in memory: %s", exc
            )

IDP_OIDC_ADAPTER = "iam.oidc_adapter.CISOOIDCAdapter"

# OAuth Dynamic Client Registration (RFC 7591), for MCP clients such as Copilot
# Studio. Off by default: once on, anyone can register a client.
OAUTH_DCR_ENABLED = os.environ.get("OAUTH_DCR_ENABLED", "False").lower() in (
    "true",
    "1",
    "yes",
)
IDP_OIDC_DCR_ENABLED = OAUTH_DCR_ENABLED
# Copilot Studio cannot present an initial access token.
IDP_OIDC_DCR_REQUIRES_INITIAL_ACCESS_TOKEN = False
OAUTH_DCR_ALLOWED_REDIRECT_HOSTS = [
    host.strip().lower()
    for host in os.environ.get("OAUTH_DCR_ALLOWED_REDIRECT_HOSTS", "").split(",")
    if host.strip()
]

# allauth issues a new refresh token at each refresh, so this is an idle limit:
# an app unused for this many days must sign in again. 0 = never expires.
OAUTH_REFRESH_TOKEN_IDLE_DAYS = int(
    os.environ.get("OAUTH_REFRESH_TOKEN_IDLE_DAYS", "30")
)
IDP_OIDC_REFRESH_TOKEN_EXPIRES_IN = OAUTH_REFRESH_TOKEN_IDLE_DAYS * 24 * 3600 or None

# An app's access token is what an MCP server sees; the app refreshes it at
# the authorization server.
IDP_OIDC_ACCESS_TOKEN_EXPIRES_IN = 3600
# Client ID Metadata Documents make the backend fetch a URL the client chooses:
# off until reviewed.
IDP_OIDC_CIMD_ENABLED = False

# MFA / WebAuthn settings
MFA_SUPPORTED_TYPES = ["recovery_codes", "totp", "webauthn"]
MFA_WEBAUTHN_ALLOW_INSECURE_ORIGIN = DEBUG  # Allow http://localhost in dev
MFA_PASSKEY_LOGIN_ENABLED = False
MFA_PASSKEY_SIGNUP_ENABLED = False
MFA_ADAPTER = "iam.adapter.MFAAdapter"

if MAIL_DEBUG:
    DEFAULT_FROM_EMAIL = "noreply@ciso.assistant"


## Huey settings
HUEY_FILE_PATH = os.environ.get("HUEY_FILE_PATH", BASE_DIR / "db" / "huey.db")

HUEY = {
    "huey_class": "huey.SqliteHuey",
    "name": "ciso_assistant",
    "utc": True,
    "filename": HUEY_FILE_PATH,
    "results": True,  # would be interesting for debug
    "immediate": False,  # set to False to run in "live" mode regardless of DEBUG, otherwise it will follow
}

AUDITLOG_RETENTION_DAYS = int(os.environ.get("AUDITLOG_RETENTION_DAYS", 90))
AUDITLOG_MAX_RECORDS = int(os.environ.get("AUDITLOG_MAX_RECORDS", 50000))
AUDITLOG_EXPORT_XLSX_MAX_ROWS = int(
    os.environ.get("AUDITLOG_EXPORT_XLSX_MAX_ROWS", 100000)
)

# Run workflow instances in a Huey worker instead of the triggering request.
# False only moves the engine into the request: a Huey consumer is required
# either way, since scheduled triggers, TTL reaping and deferred actions
# (send_email) are all Huey tasks and silently never run without one.
WORKFLOWS_ASYNC_EXECUTION = (
    os.environ.get("WORKFLOWS_ASYNC_EXECUTION", "").lower() == "true"
)

# How long a token may sit parked on a deferred action before the sweep
# treats the dispatch as lost and fails the node.
WORKFLOWS_DISPATCH_TIMEOUT_SECONDS = int(
    os.environ.get("WORKFLOWS_DISPATCH_TIMEOUT_SECONDS", 900)
)

# Kill-switch for inbound workflow webhooks: when disabled, hook
# URLs answer 404 uniformly, for environments that want no unauthenticated
# ingress at all.
WORKFLOWS_INBOUND_HOOKS = (
    os.environ.get("WORKFLOWS_INBOUND_HOOKS", "true").lower() != "false"
)

# Per-user rate limit on chat messages (DRF rate string); raised for evals
CHAT_MESSAGE_THROTTLE_RATE = os.environ.get("CHAT_MESSAGE_THROTTLE_RATE", "120/hour")

# Per-sender-IP rate limit on the unauthenticated inbound hook endpoint (DRF
# rate string, e.g. "120/min"). Keyed on the trailing X-Forwarded-For entry.
WORKFLOWS_WEBHOOK_THROTTLE_RATE = os.environ.get(
    "WORKFLOWS_WEBHOOK_THROTTLE_RATE", "120/min"
)

# Allow outbound server-side requests (webhooks, integrations, LLM URLs) to private/loopback addresses
ALLOW_PRIVATE_NETWORK_REQUESTS = os.environ.get(
    "ALLOW_PRIVATE_NETWORK_REQUESTS", "False"
).lower() in ("true", "1", "yes")
