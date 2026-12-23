#! python3
import questionary
from rich import print
from jinja2 import Environment, FileSystemLoader
from rich.markup import escape
from icecream import ic
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from urllib.parse import urlparse

# BunkerWeb variant: the "ciso-assistant" template of BunkerWeb Templates
# (https://github.com/bunkerity/bunkerweb-templates) is downloaded when the
# compose file is generated, from the release below, and checked against the
# SHA-256 of its archive (the "templates-<tag>.zip" asset of the release).
# To take a newer release: change these two values, run this script again, then
# restart the BunkerWeb scheduler.
BUNKERWEB_TEMPLATES_TAG = "v0.12"
BUNKERWEB_TEMPLATES_SHA256 = (
    "3e647734f002fe11c3a55cbb7fc928eb574c9ffb5e6a9774bfe9a1716b76d5fe"
)

BUNKERWEB_TEMPLATE_ID = "ciso-assistant"
BUNKERWEB_PLUGIN_DIR = "bunkerweb-templates"  # mounted by the compose file
BUNKERWEB_SUMS_FILE = "SHA256SUMS"  # checked by docker-compose.sh before it starts
BUNKERWEB_TIMEOUT = 30  # seconds for one network operation
BUNKERWEB_DEADLINE = 120  # seconds for the whole download
BUNKERWEB_MAX_BYTES = 32 * 1024 * 1024  # archive, and each file taken from it


class TemplateError(Exception):
    """The BunkerWeb template could not be fetched or did not pass a check"""


def get_config():
    """Collect all configuration parameters from user"""
    config = {}

    # For local deployment, we only need limited configuration
    config["mode"] = questionary.select(
        "Deployment mode", choices=["local", "VM/Remote"], default="local"
    ).ask()
    config["can_do_tls"] = questionary.confirm(
        "Is the host internet-facing and can solve an ACME challenge for TLS?",
        default=False,
    ).ask()

    # Add custom certificate configuration
    if not config["can_do_tls"]:
        config["use_custom_cert"] = questionary.confirm(
            "Would you like to use custom certificates instead of self-signed?",
            default=False,
        ).ask()

        if config["use_custom_cert"]:
            config["cert_config"] = {
                "cert_path": questionary.path(
                    "Path to certificate file (relative to compose file): ",
                    default="./certs/cert.pem",
                ).ask(),
                "key_path": questionary.path(
                    "Path to private key file (relative to compose file): ",
                    default="./certs/key.pem",
                ).ask(),
            }

    # FQDN/hostname selection
    config["fqdn"] = questionary.text(
        "Expected FQDN/hostname.\nIf you are planning to host this on a VM/remote host and access it elsewhere, make sure to set this accordingly and handle the DNS resolution (eg. /etc/hosts)",
        default="localhost",
    ).ask()

    config["port"] = questionary.text("Port to use", default="8443").ask()

    # Database selection and configuration
    config["db"] = questionary.select(
        "Choose a database", choices=["sqlite", "postgresql"], default="sqlite"
    ).ask()

    if config["db"] == "postgresql":
        config["postgres"] = {
            "name": questionary.text("Database name: ", default="ciso_assistant").ask(),
            "user": questionary.text("Database user: ", default="ciso_assistant").ask(),
            "password": questionary.password(
                "Database password: ", default="ciso_assistant"
            ).ask(),
        }

    # Proxy selection
    config["proxy"] = questionary.select(
        "Choose a proxy", choices=["caddy", "traefik", "bunkerweb"], default="caddy"
    ).ask()

    if config["proxy"] == "bunkerweb":
        config["bunkerweb"] = {
            "db_name": questionary.text("BunkerWeb DB name: ", default="db").ask(),
            "db_username": questionary.text(
                "BunkerWeb DB username: ", default="bunkerweb"
            ).ask(),
            "db_password": questionary.password(
                "BunkerWeb DB password: ", default="changeme"
            ).ask(),
            "use_ui": questionary.confirm(
                "Would you like to use the BunkerWeb UI?",
                default=True,
            ).ask(),
        }
        if config["bunkerweb"]["use_ui"]:
            if config["mode"] == "VM/Remote":
                config["bunkerweb"]["ui_fqdn"] = questionary.text(
                    "Please enter your BunkerWeb UI FQDN/hostname (must be different from CISO FQDN/hostname): ",
                    default="bw.example.com",
                ).ask()
            config["bunkerweb"]["ui_username"] = questionary.text(
                "BunkerWeb UI username: ", default="admin"
            ).ask()
            config["bunkerweb"]["ui_password"] = questionary.password(
                "BunkerWeb UI password: ", default="ChangeMe123!"
            ).ask()

    # Email configuration
    config["need_mailer"] = questionary.confirm(
        "Do you need email notifications? Mailer settings will be required",
        default=False,
    ).ask()

    if config["need_mailer"]:
        config["email"] = {
            "host": questionary.text(
                "Mailer host: ", default="host.docker.internal"
            ).ask(),
            "port": questionary.text("Mailer port: ", default="1025").ask(),
            "use_tls": questionary.confirm("Use TLS? ", default=False).ask(),
            "user": questionary.text("Mailer username: ").ask(),
            "password": questionary.password("Mailer password: ").ask(),
            "from_email": questionary.text(
                "Default from email: ", default="ciso-assistant@company.com"
            ).ask(),
        }

    # Kafka Dispatcher Configuration
    enable_dispatcher = questionary.confirm(
        "Would you like to configure the Kafka dispatcher? This requires a kafka broker to be running.",
        default=False,
    ).ask()

    if enable_dispatcher:
        config["kafka_dispatcher"] = {
            "enabled": True,
            "broker_url": questionary.text(
                "Enter the Kafka broker URL (e.g., localhost:9092):",
                default="localhost:9092",
            ).ask(),
            "observation_topic": questionary.text(
                "Enter the Kafka topic for dispatcher events (e.g., observation):",
                default="observation",
            ).ask(),
            "errors_topic": questionary.text(
                "Enter the topic name for error messages (e.g., errors):",
                default="errors",
            ).ask(),
            "authentication": questionary.select(
                "How would you like to authenticate requests to the CISO Assistant API using the dispatcher (credentials/token)?",
                choices=["credentials", "token"],
                default="credentials",
            ).ask(),
        }
        if config["kafka_dispatcher"]["authentication"] == "credentials":
            config["kafka_dispatcher"]["credentials"] = {
                "user_email": questionary.text(
                    "Enter the email of the CISO Assistant user account"
                ).ask(),
                "user_password": questionary.password(
                    "Enter the password of the CISO Assistant user account"
                ).ask(),
            }
            config["kafka_dispatcher"]["auto_renew_session"] = questionary.confirm(
                "Enable silent reauthentication to the CISO Assistant API on session expiry?",
                default=True,
            ).ask()
        elif config["kafka_dispatcher"]["authentication"] == "token":
            config["kafka_dispatcher"]["token"] = questionary.password(
                "Enter access token"
            ).ask()
        kafka_use_auth = questionary.confirm(
            "Does your Kafka broker require authentication?",
            default=False,
        ).ask()
        config["kafka_dispatcher"]["use_auth"] = kafka_use_auth
        if kafka_use_auth:
            config["kafka_dispatcher"]["sasl_mechanism"] = "PLAIN"
            config["kafka_dispatcher"]["sasl_username"] = questionary.text(
                "Enter the username of your Kafka service account"
            ).ask()
            config["kafka_dispatcher"]["sasl_password"] = questionary.password(
                "Enter the password of your Kafka service account"
            ).ask()

        use_s3 = questionary.confirm(
            "Would you like to connect a S3 bucket to the dispatcher? This can be used e.g. to upload files to the CISO Assistant backend.",
            default=True,
        ).ask()

        config["kafka_dispatcher"]["s3_url"] = ""
        config["kafka_dispatcher"]["s3_access_key"] = ""
        config["kafka_dispatcher"]["s3_secret_key"] = ""
        if use_s3:
            config["kafka_dispatcher"]["s3_url"] = questionary.text(
                "Enter the S3 storage URL (e.g., http://localhost:9000)",
                default="http://localhost:9000",
            ).ask()
            config["kafka_dispatcher"]["s3_access_key"] = questionary.text(
                "Enter the S3 access key (leave blank if using public S3 storage)",
            ).ask()
            config["kafka_dispatcher"]["s3_secret_key"] = ""
            if config["kafka_dispatcher"]["s3_access_key"]:
                config["kafka_dispatcher"]["s3_secret_key"] = questionary.password(
                    "Enter the S3 secret key",
                ).ask()
    else:
        config["kafka_dispatcher"] = {"enabled": False}

    # MCP server, opt-in: it publishes a tool surface external AI agents can drive
    enable_mcp = questionary.confirm(
        "Would you like to expose the MCP server for AI assistants "
        "(Claude, Copilot Studio, ChatGPT)? It is served at /mcp behind your proxy.",
        default=False,
    ).ask()

    # what apps may do is set in the app: the mcp and mcp_write feature flags
    config["mcp"] = {"enabled": bool(enable_mcp)}

    # Shared cache, opt-in: one more container for the operator to run. MCP
    # sign-in needs it, so it comes with MCP.
    if enable_mcp:
        print(
            "[yellow]memcached is included: AI app sign-in needs a cache "
            "shared by the backend workers.[/yellow]"
        )
        config["memcached"] = {"enabled": True}
    else:
        config["memcached"] = {
            "enabled": questionary.confirm(
                "Would you like to run memcached as a cache shared by the backend workers? "
                "Without it, each worker counts login rate limits on its own.",
                default=False,
            ).ask()
        }

    # Debug mode should be explicitly opted into, even for SQLite deployments.
    config["enable_debug"] = questionary.confirm(
        "Enable debug mode?", default=False
    ).ask()

    return config


def generate_compose_file(config):
    """Render the text of docker-compose-custom.yml based on configuration"""
    env = Environment(loader=FileSystemLoader("templates"), autoescape=True)

    # Get template name based on database and proxy choice
    template_name = f"docker-compose-{config['db']}-{config['proxy']}.yml.j2"

    try:
        template = env.get_template(template_name)
    except Exception as e:
        print(f"[red]Error: Template {template_name} not found![/red]")
        print(
            "[yellow]Please ensure you have the following template file in your templates directory:[/yellow]"
        )
        print(f"[yellow]templates/{template_name}[/yellow]")
        print(
            "[yellow]Expected template name format: docker-compose-local-<db>-<proxy>.yml.j2[/yellow]"
        )
        print("[yellow]Where <db> is one of: sqlite, postgresql[/yellow]")
        print("[yellow]And <proxy> is one of: caddy, traefik, bunkerweb[/yellow]")
        raise e

    # Render template with configuration
    compose_content = template.render(config)

    lines = compose_content.splitlines()
    filtered = [line for line in lines if line.strip() != ""]

    return "\n".join(filtered)


def write_compose_file(content):
    """Write docker-compose-custom.yml in one step, through a temporary file beside it:
    a failure leaves the previous file as it was"""
    path = "docker-compose-custom.yml"
    tmp = f".{path}.{os.getpid()}"
    # the file holds passwords: never create it wider than the one it replaces
    mode = stat.S_IMODE(os.stat(path).st_mode) if os.path.isfile(path) else 0o666
    try:
        with open(
            tmp,
            "x",
            encoding="utf-8",
            opener=lambda p, flags: os.open(p, flags, mode),
        ) as f:
            f.write(content)
        if os.path.isfile(path):
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
    finally:
        if os.path.lexists(tmp):
            os.unlink(tmp)


def validate_cert_paths(config):
    """Validate that certificate files exist if custom certs are enabled"""
    if not config.get("can_do_tls") and config.get("use_custom_cert"):
        cert_path = config["cert_config"]["cert_path"]
        key_path = config["cert_config"]["key_path"]

        if not os.path.exists(cert_path):
            print(f"[red]Error: Certificate file not found at {cert_path}[/red]")
            return False

        if not os.path.exists(key_path):
            print(f"[red]Error: Private key file not found at {key_path}[/red]")
            return False

    return True


def bunkerweb_templates_source():
    """Address and SHA-256 of the archive: the pinned release, or the overrides"""
    url = os.environ.get("BUNKERWEB_TEMPLATES_URL") or (
        "https://github.com/bunkerity/bunkerweb-templates/releases/download/"
        f"{BUNKERWEB_TEMPLATES_TAG}/templates-{BUNKERWEB_TEMPLATES_TAG}.zip"
    )
    sha256 = os.environ.get("BUNKERWEB_TEMPLATES_SHA256") or BUNKERWEB_TEMPLATES_SHA256
    return url, sha256


def bunkerweb_plugin_json():
    """plugin.json of the folder. BunkerWeb skips a plugin whose version did not
    change, so the version is the release tag."""
    return {
        "id": BUNKERWEB_PLUGIN_DIR,
        "name": "BunkerWeb templates",
        "description": "Community templates from bunkerity/bunkerweb-templates",
        "version": BUNKERWEB_TEMPLATES_TAG.lstrip("v"),
        "stream": "no",
        "settings": {},
    }


def download_archive(url):
    """Download the archive in memory, within a size and a time limit"""
    if urlparse(url).scheme not in ("http", "https"):
        raise TemplateError("the address is not an http or https URL")
    data = bytearray()
    deadline = time.monotonic() + BUNKERWEB_DEADLINE
    try:
        with urllib.request.urlopen(url, timeout=BUNKERWEB_TIMEOUT) as response:  # nosec B310
            if response.status != 200:
                raise TemplateError(f"HTTP status {response.status}")
            while chunk := response.read1(64 * 1024):
                data += chunk
                if len(data) > BUNKERWEB_MAX_BYTES:
                    raise TemplateError("the archive is larger than 32 MiB")
                if time.monotonic() > deadline:
                    raise TemplateError(
                        f"no complete answer within {BUNKERWEB_DEADLINE} s"
                    )
    except urllib.error.HTTPError as e:
        raise TemplateError(f"HTTP status {e.code}") from e
    except (OSError, http.client.HTTPException, ValueError) as e:
        raise TemplateError(f"download failed: {e}") from e
    return bytes(data)


def check_archive_member(info):
    """Refuse a member that is not a plain file or folder with a safe relative path"""
    name = info.filename
    mode = info.external_attr >> 16
    if (
        not name
        or name.startswith("/")
        or "\\" in name
        or "\0" in name
        or re.match(r"[A-Za-z]:", name)
        or ".." in name.split("/")
    ):
        raise TemplateError(f"the archive holds a member with an unsafe path: {name!r}")
    if mode and not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
        raise TemplateError(f"the archive holds a link or special file: {name!r}")


def check_template(raw, has_config, source, holder):
    """The template must be the wanted one and every config it lists must be there.
    Used for the archive as well as for a folder already on disk."""
    try:
        template = json.loads(raw)
        listed = template["configs"]
        template_id = template["id"]
        if not isinstance(listed, list) or not all(isinstance(c, str) for c in listed):
            raise TypeError("configs is not a list of paths")
        if not listed:
            raise TypeError("configs is empty")
    except (ValueError, KeyError, TypeError) as e:
        raise TemplateError(f"{source} is not a usable template: {e}") from e
    if template_id != BUNKERWEB_TEMPLATE_ID:
        raise TemplateError(f"{source} is the template {template_id!r}")
    for config_path in listed:
        if not has_config(config_path):
            raise TemplateError(f"{holder} has no configs/{config_path}")


def folder_problem(folder):
    """Why the folder is not a usable copy of the template, or None"""
    try:
        with open(os.path.join(folder, BUNKERWEB_SUMS_FILE)) as f:
            if f.read() != folder_sums(folder):
                return f"files changed since {BUNKERWEB_SUMS_FILE} was written"
    except FileNotFoundError:
        pass  # a folder made by hand has none yet
    except (OSError, UnicodeDecodeError) as e:
        return str(e)
    templates = os.path.join(folder, "templates")
    template_file = os.path.join(templates, f"{BUNKERWEB_TEMPLATE_ID}.json")
    configs = os.path.join(templates, BUNKERWEB_TEMPLATE_ID, "configs")
    try:
        with open(template_file, "rb") as f:
            raw = f.read(BUNKERWEB_MAX_BYTES)
        check_template(
            raw,
            lambda config_path: os.path.isfile(os.path.join(configs, config_path)),
            template_file,
            "the folder",
        )
    except (OSError, TemplateError) as e:
        return str(e)
    return None


def folder_sums(folder):
    """The text of SHA256SUMS: one line per file of the folder, apart from that file
    itself, in the format of sha256sum, sorted by path"""
    sums = []
    for dirpath, _, names in os.walk(folder):
        for name in names:
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, folder).replace(os.sep, "/")
            if rel != BUNKERWEB_SUMS_FILE and os.path.isfile(path):
                with open(path, "rb") as f:
                    sums.append((rel, hashlib.sha256(f.read()).hexdigest()))
    return "".join(f"{digest}  {rel}\n" for rel, digest in sorted(sums))


def write_folder_sums(folder):
    """Write SHA256SUMS in the folder: docker-compose.sh checks it, as the shell cannot
    read the JSON that check_template reads"""
    path = os.path.join(folder, BUNKERWEB_SUMS_FILE)
    with open(path, "w") as f:
        f.write(folder_sums(folder))
    os.chmod(path, 0o644)


def write_plugin_folder(archive, folder):
    """Write the BunkerWeb plugin folder from the archive: plugin.json,
    templates/<id>.json and templates/<id>/configs/"""
    try:
        with zipfile.ZipFile(archive) as zf:
            infos = zf.infolist()
            for info in infos:
                check_archive_member(info)
            if len({info.filename for info in infos}) != len(infos):
                raise TemplateError("the archive holds the same member twice")

            prefix = BUNKERWEB_TEMPLATE_ID + "/"
            files = {}  # path in the plugin folder -> archive member
            for info in infos:
                if info.is_dir() or not info.filename.startswith(prefix):
                    continue
                rel = info.filename[len(prefix) :]
                if rel == "template.json":
                    files[f"templates/{BUNKERWEB_TEMPLATE_ID}.json"] = info
                elif rel.startswith("configs/"):
                    files[f"templates/{BUNKERWEB_TEMPLATE_ID}/{rel}"] = info
            template_path = f"templates/{BUNKERWEB_TEMPLATE_ID}.json"
            if template_path not in files:
                raise TemplateError(f"the archive has no {prefix}template.json")
            if any(info.file_size > BUNKERWEB_MAX_BYTES for info in files.values()):
                raise TemplateError("a file of the archive is too large")

            contents = {path: zf.read(info) for path, info in files.items()}
    except TemplateError:
        raise
    except Exception as e:  # zipfile raises many types on a damaged archive
        raise TemplateError(f"the archive cannot be read: {e}") from e

    check_template(
        contents[template_path],
        lambda config_path: (
            f"templates/{BUNKERWEB_TEMPLATE_ID}/configs/{config_path}" in contents
        ),
        f"{prefix}template.json",
        "the archive",
    )

    contents["plugin.json"] = (
        json.dumps(bunkerweb_plugin_json(), indent=2) + "\n"
    ).encode()

    root = os.path.realpath(folder)
    for path, content in contents.items():
        target = os.path.realpath(os.path.join(root, path))
        if os.path.commonpath([root, target]) != root:
            raise TemplateError(f"{path!r} falls outside the plugin folder")
        # readable by the BunkerWeb container, whatever the umask
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as f:
            f.write(content)
        os.chmod(target, 0o644)
    write_folder_sums(root)
    for dirpath, _, _ in os.walk(root):
        os.chmod(dirpath, 0o755)  # nosec B103


def make_folder_readable(folder):
    """Let the BunkerWeb container read a folder made by hand under a strict umask.
    Only touches what it cannot read: the folder may belong to someone else."""
    for dirpath, _, names in os.walk(folder):
        for path, wanted in [(dirpath, 0o755)] + [
            (os.path.join(dirpath, name), 0o644) for name in names
        ]:
            mode = stat.S_IMODE(os.stat(path).st_mode)
            if wanted & 0o005 & ~mode:
                os.chmod(path, mode | wanted)


def replace_folder(new, target):
    """Put the new folder in place of the old one, which is kept aside: returns
    its path, or None. The old one comes back if the swap fails."""
    old = f"{new}.old" if os.path.lexists(target) else None
    try:
        if old:
            os.rename(target, old)
        os.rename(new, target)
    except BaseException:  # also Ctrl-C: the paths tell how far the swap got
        if not os.path.lexists(new):
            os.rename(target, new)
        if old and os.path.lexists(old):
            os.rename(old, target)
        raise
    return old


def restore_folder(swap):
    """Undo replace_folder after a later step failed. swap is (new, old) as
    install_bunkerweb_template returns it, or None."""
    if swap is None:
        return
    new, old = swap
    try:
        os.rename(BUNKERWEB_PLUGIN_DIR, new)  # the free path is where the new one goes
        if old:
            os.rename(old, BUNKERWEB_PLUGIN_DIR)
        shutil.rmtree(new, ignore_errors=True)
    except OSError as e:
        print(
            f"[yellow]Could not put ./{BUNKERWEB_PLUGIN_DIR} back as it was ({escape(str(e))}): "
            f"the new folder is {escape(new)}, the previous one {escape(str(old))}[/yellow]"
        )
        return
    print(
        f"[yellow]./{BUNKERWEB_PLUGIN_DIR} is back as it was before this run[/yellow]"
    )


def drop_previous_folder(swap):
    """Remove the previous folder, once the compose file is in place"""
    if swap is None or swap[1] is None:
        return
    try:
        shutil.rmtree(swap[1])
    except OSError as e:
        print(
            f"[yellow]The previous folder is now {escape(swap[1])} and could not be removed ({escape(str(e))}): remove it yourself, with sudo if it belongs to root[/yellow]"
        )


def install_bunkerweb_template():
    """Make sure ./bunkerweb-templates holds the wanted release of the template.
    Raises TemplateError, and then leaves the folder as it was. Returns None when
    the folder is kept, else (new, old) for restore_folder and drop_previous_folder:
    the previous folder stays aside until the caller is done."""
    url, sha256 = bunkerweb_templates_source()
    version = BUNKERWEB_TEMPLATES_TAG.lstrip("v")

    if not re.fullmatch(r"[0-9a-fA-F]{64}", sha256):
        raise TemplateError(
            f"the SHA-256 of the archive is {sha256!r}, not 64 hexadecimal characters: "
            "set BUNKERWEB_TEMPLATES_SHA256 in make_config.py"
        )
    sha256 = sha256.lower()

    # a folder already at the wanted version needs no network, if it is sound
    try:
        with open(os.path.join(BUNKERWEB_PLUGIN_DIR, "plugin.json")) as f:
            current = json.load(f).get("version")
    except (OSError, ValueError, AttributeError):
        current = None
    if current == version:
        problem = folder_problem(BUNKERWEB_PLUGIN_DIR)
        sums = os.path.join(BUNKERWEB_PLUGIN_DIR, BUNKERWEB_SUMS_FILE)
        if problem is None and not os.path.lexists(sums):
            try:
                write_folder_sums(BUNKERWEB_PLUGIN_DIR)
                print(f"[yellow]Wrote ./{sums}: the folder had none[/yellow]")
            except OSError as e:
                problem = f"{BUNKERWEB_SUMS_FILE} cannot be written: {e}"
        if problem is None:
            try:
                make_folder_readable(BUNKERWEB_PLUGIN_DIR)
            except OSError as e:
                problem = f"the BunkerWeb container cannot read it: {e}"
        if problem is None:
            print(
                f"[green]Keeping ./{BUNKERWEB_PLUGIN_DIR}: it already holds the BunkerWeb "
                f"template {BUNKERWEB_TEMPLATES_TAG}, nothing to download[/green]"
            )
            return None
        print(
            f"[yellow]./{BUNKERWEB_PLUGIN_DIR} is at version {version} but not usable "
            f"({escape(problem)}): downloading it again[/yellow]"
        )

    print(f"Downloading the BunkerWeb template from {escape(url)}")
    archive = download_archive(url)
    digest = hashlib.sha256(archive).hexdigest()
    if digest != sha256:
        raise TemplateError(
            f"the SHA-256 of the archive is {digest}, expected {sha256}"
        )

    # build next to the target, so the swap is a rename and a failure leaves nothing
    new = tempfile.mkdtemp(prefix=f".{BUNKERWEB_PLUGIN_DIR}-", dir=".")
    try:
        write_plugin_folder(io.BytesIO(archive), new)
        old = replace_folder(new, BUNKERWEB_PLUGIN_DIR)
    except OSError as e:
        raise TemplateError(f"could not write ./{BUNKERWEB_PLUGIN_DIR}: {e}") from e
    finally:
        shutil.rmtree(new, ignore_errors=True)  # nothing left after a failure
    print(
        f"[green]Wrote ./{BUNKERWEB_PLUGIN_DIR} (BunkerWeb template "
        f"{BUNKERWEB_TEMPLATES_TAG}, SHA-256 checked)[/green]"
    )
    return new, old


def print_template_failure(error):
    """Say what failed and how to do it by hand"""
    url, sha256 = bunkerweb_templates_source()
    print(
        f"[red]Error: could not prepare the BunkerWeb template: {escape(str(error))}[/red]"
    )
    print(f"[red]Address: {escape(url)}[/red]")
    print(
        "[yellow]No compose file was written. To prepare the folder by hand:\n"
        f"1. Download the archive from the address above and check that its SHA-256 is {sha256}\n"
        f"2. Move any ./{BUNKERWEB_PLUGIN_DIR} folder out of the way, then create "
        f"./{BUNKERWEB_PLUGIN_DIR}/plugin.json holding "
        f"{escape(json.dumps(bunkerweb_plugin_json()))}\n"
        f"3. Copy {BUNKERWEB_TEMPLATE_ID}/template.json of the archive to "
        f"./{BUNKERWEB_PLUGIN_DIR}/templates/{BUNKERWEB_TEMPLATE_ID}.json and the folder "
        f"{BUNKERWEB_TEMPLATE_ID}/configs/ to ./{BUNKERWEB_PLUGIN_DIR}/templates/{BUNKERWEB_TEMPLATE_ID}/configs/\n"
        "Then run this script again: a folder at the wanted version is kept as it is.[/yellow]"
    )


def main():
    print("[blue]CISO Assistant Docker Compose Configuration Builder[/blue]")

    config = get_config()
    ic(config)  # Debug output

    if not validate_cert_paths(config):
        print(
            "[red]Certificate validation failed. Please check the paths and try again.[/red]"
        )
        return

    # Order: render the compose file, install the template folder (the previous one
    # stays aside), write the compose file, then drop the previous folder. A failure
    # anywhere leaves the folder and the compose file as they were.
    compose_content = generate_compose_file(config)

    swap = None
    if config["proxy"] == "bunkerweb":
        try:
            swap = install_bunkerweb_template()
        except TemplateError as e:
            print_template_failure(e)
            sys.exit(1)

    try:
        write_compose_file(compose_content)
    except OSError as e:
        restore_folder(swap)
        print(
            f"[red]Error: could not write docker-compose-custom.yml: {escape(str(e))}[/red]"
        )
        sys.exit(1)
    except BaseException:  # for example Ctrl-C
        restore_folder(swap)
        raise
    drop_previous_folder(swap)

    print("[green]Successfully generated docker-compose-custom.yml[/green]")

    # Show next steps
    print("\n[yellow]Next steps:[/yellow]")
    print(
        "1. Review the generated docker-compose-custom.yml file, and adjust it if needed"
    )
    if config.get("use_custom_cert"):
        print("2. Ensure your certificate files are in place:")
        print(f"   - Certificate: {config['cert_config']['cert_path']}")
        print(f"   - Private key: {config['cert_config']['key_path']}")
        if config["proxy"] == "bunkerweb":
            print(
                f"   - You will need to adjust the ownership of the files to the user running the BunkerWeb container: chown 101:101 {config['cert_config']['cert_path']} {config['cert_config']['key_path']}"
            )
    if config["db"] == "postgresql":
        print("3. Make sure PostgreSQL passwords are properly set")
    if config["need_mailer"]:
        print("4. Verify email configuration settings")
    print(
        "5. Run './docker-compose.sh' and follow the instructions to create the first admin user"
    )
    print(f"6. Access the application at https://{config['fqdn']}:{config['port']}")
    if config["proxy"] == "bunkerweb" and config["bunkerweb"]["use_ui"]:
        if config["mode"] == "VM/Remote":
            print(
                f"7. Access the BunkerWeb UI at https://{config['bunkerweb']['ui_fqdn']}:{config['port']} with credentials {config['bunkerweb']['ui_username']}:{config['bunkerweb']['ui_password']}"
            )
        else:
            print(
                f"7. Access the BunkerWeb UI at http://{config['fqdn']}:7010 with credentials {config['bunkerweb']['ui_username']}:{config['bunkerweb']['ui_password']}"
            )


if __name__ == "__main__":
    main()
