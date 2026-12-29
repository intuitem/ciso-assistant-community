# CISO Assistant CLI (CLICA)

CLICA is a command-line interface tool for interacting with the CISO Assistant REST API. It provides powerful functionality for importing and managing cybersecurity data, including risk assessments, assets, controls, and evidence.

## Table of Contents

- [Installation](#installation)
- [Authentication Setup](#authentication-setup)
- [Configuration](#configuration)
- [Available Commands](#available-commands)
  - [Query Commands](#query-commands)
  - [Import Commands](#import-commands)
  - [File Upload Commands](#file-upload-commands)
  - [Instance Management Commands](#instance-management-commands)
- [MCP Integration](#mcp-integration)
- [Examples](#examples)
- [Troubleshooting](#troubleshooting)

## Installation

### Prerequisites

- Python 3.14 or higher
- [uv](https://docs.astral.sh/uv/) (the project is managed with `uv`; install via `curl -LsSf https://astral.sh/uv/install.sh | sh` or your package manager)

### Setup

From the `cli/` directory:

```bash
uv sync
```

This creates a `.venv/` and installs the locked dependencies from `uv.lock`. Run CLI commands with `uv run` (see examples below), or activate the venv manually with `source .venv/bin/activate`.

### Dependencies

Runtime dependencies are declared in [`pyproject.toml`](./pyproject.toml) and pinned in [`uv.lock`](./uv.lock). Use `uv add <pkg>` / `uv remove <pkg>` to manage them — do not edit `uv.lock` by hand.

## Authentication Setup

CLICA uses Personal Access Tokens (PAT) for authentication with the CISO Assistant API.

### Step 1: Generate a PAT in CISO Assistant

1. Log into your CISO Assistant instance
2. Select "My Profile"
3. Go to "Settings"
4. Generate a new Personal Access Token
5. Copy the token for use in the next step

### Step 2: Configure Authentication

Create or use existing `.clica.env` file in the CLI directory with the following content:

```env
TOKEN=
API_URL=http://localhost:8000/api
VERIFY_CERTIFICATE=true
```

**Configuration Parameters:**

- `TOKEN`: Your Personal Access Token from CISO Assistant
- `API_URL`: The base URL of your CISO Assistant API endpoint
- `VERIFY_CERTIFICATE`: Set to `false` if using self-signed certificates (not recommended for production)

## Configuration

The CLI uses environment variables for configuration. Make sure your `.clica.env` file is properly configured before running any commands.

> [!WARNING]
> Never commit your `.clica.env` file to version control as it contains sensitive authentication information.

## Available Commands

### Query Commands

These commands retrieve information from your CISO Assistant instance:

#### `get_folders`

Retrieves all available folders/domains from your CISO Assistant instance.

```bash
uv run clica.py get-folders
```

**Output:** JSON list of all folders with their IDs and names.

#### `get_perimeters`

Lists all available perimeters in your CISO Assistant instance.

```bash
uv run clica.py get-perimeters
```

**Output:** JSON list of perimeters organized by folder.

#### `get_matrices`

Retrieves all loaded risk matrices from the Global folder.

```bash
uv run clica.py get-matrices
```

**Output:** JSON list of available risk matrices with their IDs and names.

### Import Commands

Most import commands now leverage the same “Data Wizard” backend that powers the enterprise UI. These commands accept the Excel/CSV templates described in the [documentation](https://intuitem.gitbook.io/ciso-assistant/guide/data-import-wizard) and share a common set of options:

- `--file` (required): Path to the template to upload.
- `--folder`: Folder/domain name or UUID. Required for models that need a domain. Individual rows in the template can still override the folder via their `domain` column.
- `--perimeter`: Perimeter name or UUID (only for models that require it).
- `--framework`: Framework name or UUID (Compliance Assessments only).
- `--matrix`: Risk matrix name or UUID (Risk Assessments and EBIOS RM studies).

You can pass either UUIDs or human-readable names; the CLI resolves names through the `/ids/` endpoints.

Supported Data Wizard commands:

| Command | Model type | Required CLI options |
| --- | --- | --- |
| `import-assets` | Asset | `--folder` |
| `import-applied-controls` | AppliedControl | `--folder` |
| `import-evidences` | Evidence | `--folder` |
| `import-users` | User | — |
| `import-folders` | Folder | — |
| `import-perimeters` | Perimeter | `--folder` |
| `import-compliance-assessments` | ComplianceAssessment | `--perimeter`, `--framework` |
| `import-cyfun-assessment` | CyFunAssessment | `--folder` or `--perimeter` |
| `import-findings-assessments` | FindingsAssessment | `--perimeter` |
| `import-risk-assessment` | RiskAssessment | `--perimeter`, `--matrix` |
| `import-elementary-actions` | ElementaryAction | `--folder` |
| `import-reference-controls` | ReferenceControl | `--folder` |
| `import-threats` | Threat | `--folder` |
| `import-processings` | Processing | `--folder` |
| `import-tprm` | TPRM | `--folder` |
| `import-ebios-rm-study-arm` | EbiosRMStudyARM | `--folder`, `--matrix` |
| `import-ebios-rm-study` | EbiosRMStudyExcel | `--folder`, `--matrix` |
| `import-ebios-rm-study-egerie-xml` | EbiosRMStudyEgerieXML | `--folder`, `--matrix` |
| `import-bia` | BusinessImpactAnalysis | — |
Example:

```bash
uv run clica.py import-assets \
  --file data-wizard-assets.xlsx \
  --folder "Global"
```

### File Upload Commands

#### `upload-attachment`

Uploads a file as an attachment to an existing evidence record.

```bash
uv run clica.py upload-attachment \
  --file /path/to/document.pdf \
  --name "Asset Management Policy"
```

**Parameters:**

- `--file`: Path to the file to upload
- `--name`: Name or UUID of the existing evidence record to attach the file to. If several evidences share the name, the command refuses it and you need to pass the UUID

The command exits with code 1 if the file was not attached or the upload could not be confirmed.

### Backup and Restore Commands

#### `backup_full`

Saves the database and the evidence attachments to a directory that `restore-full` can read.

```bash
uv run clica.py backup-full --dest-dir ./db --batch-size 200 --resume
```

**Parameters:**

- `--dest-dir`: Destination directory to save backup files (default: `./db_backup`)
- `--batch-size`: Number of files to download per batch (default: 200, which is also the most the server accepts)
- `--resume/--no-resume`: Reuse the files listed in the directory's existing manifest instead of downloading them again (default: True)

**Requirements:**

- The `backup` permission on the root folder

**Output:**

- `backup.json.gz`: Compressed database backup
- `backup-manifest.jsonl`: JSON Lines manifest of the downloaded files with their hashes
- `attachments/evidence-revisions/`: Directory containing all attachment files with naming pattern `{evidence_id}_v{version}_{filename}`
- `attachments/quarantine/`: Attachments whose content does not match the hash recorded on the server. They are kept for manual review, left out of the manifest and never restored

**How it works:**

1. **Database backup**: Downloads the database as `backup.json.gz`, replacing any previous one in the directory
2. **Metadata**: Lists all the attachments on the server
3. **Resume**: Skips files that are in the manifest with the same hash and still on disk
4. **Download**: Fetches the other files in batches and checks each one against its recorded hash
5. **Manifest**: Writes the manifest once all batches have been processed

**Exit code:**

The command exits with code 1 and prints `Backup incomplete` when some attachments are missing, unreadable or do not match their hash, or when a batch fails. Run it again on the same directory to fetch only what is missing.

It also exits with code 1 when the database or the attachment list cannot be downloaded.

**Notes:**

- The manifest is only written at the end. If the command is killed before that, the files downloaded during that run are downloaded again next time
- Attachments with no recorded hash on the server are saved with a warning, since their content cannot be verified

#### `restore_full`

Restores the database and the evidence attachments from a `backup-full` directory, in a single request.

```bash
uv run clica.py restore-full --src-dir ./db --verify-hashes
```

**Parameters:**

- `--src-dir`: Source directory containing backup files (default: `./db_backup`)
- `--verify-hashes/--no-verify-hashes`: Verify local file hashes before upload (default: True)

**Requirements:**

- `backup.json.gz` in the source directory
- `backup-manifest.jsonl` and `attachments/evidence-revisions/` in the source directory, to restore attachments. Without the manifest, only the database is restored
- A target instance running the same version as the one that produced the backup
- The `restore` permission on the root folder

**How it works:**

1. **Select attachments**: Keeps the manifest entries whose evidence revision is in the database backup, and counts the attachments the database backup expects but the directory does not have
2. **Verify hashes** (optional): Leaves out local files that do not match the hash in the manifest
3. **Upload**: Sends the database backup and the attachments together
4. **Restore**: The server replaces the database, then saves the attachments. It skips files it already stores with the same hash

**Exit code:**

The command exits with code 1 and prints `Restore incomplete` when the database was restored but some attachments were not:

- attachments are missing from the backup directory
- local files failed hash verification
- the server reported attachment errors
- attachment files are present but `backup-manifest.jsonl` is missing

It also exits with code 1 when `backup.json.gz` is missing or unreadable, or when the server rejects the restore.

**Notes:**

- An interrupted restore does not resume: run the command again to send everything
- The attachments are assembled in a temporary file before the upload, so you need free disk space for a second copy of them
- The server reads the whole upload into memory

> [!WARNING]
> Restoring a backup will **replace all existing data** in your CISO Assistant instance. Make sure you have a current backup before performing a restore operation.

> [!TIP]
> **Best Practices:**
> - Run `backup-full` regularly, and check its exit code
> - Keep the manifest file with the backup: attachments cannot be restored without it
> - Generate a new Personal Access Token after the restore: backups do not contain them

**Technical Details:**

- **Format**: Each attachment is transmitted as `[4-byte length][JSON header][file bytes]`, for both backup and restore
- **Hashing**: SHA256
- **Manifest**: JSON Lines, one entry per attachment

### Domain Export and Import Commands

These commands wrap the domain (folder) export/import endpoints, giving community users access to a capability that is otherwise only surfaced in the enterprise frontend.

#### `export-domain`

Exports a single domain (folder) and its content as a zip archive (`data.json` dump plus evidence attachments).

```bash
uv run clica.py export-domain --folder "My Domain" --output ./my-domain.zip
```

**Parameters:**

- `--folder`: Domain name or UUID to export (required)
- `--output`: Output zip path (default: `./<folder>-domain-export.zip`)
- `--include-assignments`: Also export who objects are assigned to (users by email address, teams by name), their commitments and the audit assignments, so an import can restore them (default: off, the archive holds the objects only). Third-party contacts (name, email address, phone number) are exported either way

**Notes:**

- Requires `view` permission on every object type contained in the domain.

#### `import-domain`

Imports a domain from an export zip into a new folder.

```bash
uv run clica.py import-domain --file ./my-domain.zip --name "My Domain (restored)"
```

**Parameters:**

- `--file`: Path to the domain export zip to import (required)
- `--name`: Name for the imported domain (default: the zip file name)
- `--load-missing-libraries`: Load libraries referenced by the dump that are missing on the target

**Notes:**

- Requires `add_folder` permission on the root folder.

### Instance Management Commands


## MCP Integration

CLICA includes Model Context Protocol (MCP) integration for use with Claude Desktop and other MCP-compatible clients.

### Setup for Claude Desktop

1. Make sure the CLI is installed (see [Installation](#installation) — `uv sync` from the `cli/` directory), and that you also have Node.js and Claude Desktop.
2. Configure your `.mcp.env` file with the same parameters as `.clica.env`.
3. Update Claude Desktop configuration (`~/Library/Application Support/Claude/claude_desktop_config.json` on macOS). `uv` will resolve and run the locked environment for you:

```json
{
  "mcpServers": {
    "ciso-assistant": {
      "command": "/full/path/to/uv",
      "args": ["--directory", "/full/path/to/cli/folder", "run", "ca_mcp.py"]
    }
  }
}
```

4. Restart Claude Desktop

### Available MCP Tools

- `get_risk_scenarios()`: Retrieve risk scenarios from CISO Assistant
- `get_applied_controls()`: Retrieve applied controls/action plan
- `get_audits_progress()`: Retrieve compliance assessment progress

## Examples

### Complete Risk Assessment Import

```bash
# First, check available folders, perimeters, and matrices
uv run clica.py get-folders
uv run clica.py get-perimeters
uv run clica.py get-matrices

# Import a complete risk assessment via the Data Wizard backend
uv run clica.py import-risk-assessment \
  --file data-wizard-risk-assessments.xlsx \
  --perimeter "IT Infrastructure" \
  --matrix "4x4 risk matrix from EBIOS-RM"
```

### Import Supporting Data

```bash
# Import assets using the Data Wizard backend
uv run clica.py import-assets --file data-wizard-assets.xlsx --folder "Global"

# Import applied controls
uv run clica.py import-applied-controls --file data-wizard-controls.xlsx --folder "Global"

# Import evidence records
uv run clica.py import-evidences --file data-wizard-evidences.xlsx --folder "Global"

# Upload supporting documents
uv run clica.py upload-attachment \
  --file "security_policy.pdf" \
  --name "Information Security Policy"
```

### Backup and Restore Operations

```bash
# Create a full backup with timestamp
BACKUP_DATE=$(date +%Y-%m-%d_%H-%M-%S)
uv run clica.py backup-full --dest-dir "./backups/backup-$BACKUP_DATE"

# List backups
ls -lh ./backups/

# Restore from a specific backup
uv run clica.py restore-full --src-dir "./backups/backup-2024-01-15_10-30-00"

# Automated daily backup (can be added to cron)
uv run clica.py backup-full --dest-dir "/var/backups/ciso-assistant/$(date +%Y-%m-%d)"
```

## Troubleshooting

### Error Messages

- `"No authentication token available"`: Configure your PAT token in `.clica.env`
- `"something went wrong. check authentication"`: Verify your token and API URL
### Getting Help

For additional support:

1. Check the CISO Assistant documentation
2. Verify your API endpoint is accessible
3. Review the Data Wizard templates for proper formatting
4. Ensure all required dependencies are installed
5. Contact us on our Discord !

## Security Considerations

- Never commit `.clica.env` or `.mcp.env` files to version control
- Use `VERIFY_CERTIFICATE=true` in production environments
