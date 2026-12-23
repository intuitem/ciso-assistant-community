## Using the config builder

- Install Python
- Create a virtual env
- Install dependencies (`requirements.txt`)
- Run `python3 make_config.py`
- Review the generated file and adapt it if needed
- Run `docker-compose.sh` and follow the instructions. First initialization could take up to 2 mn.

Note: if you are looking for a striped variant with no proxy, checkout the file in `docker-compose-barebone.yml` on which you'll be able to access the app on `https://localhost:3000`. In this case, and since SvelteKit (node server) will be directly exposed, make sure to always have the `ORIGIN` variable at the frontend matching the `CISO_ASSISTANT_URL` at the backend to avoid getting blocked by the CSRF protection.

The barebone setup is not recommended and not part of the supported variant and only serves as a reference for other implementation.

## BunkerWeb template

The BunkerWeb variant applies the `ciso-assistant` template of [bunkerity/bunkerweb-templates](https://github.com/bunkerity/bunkerweb-templates) (routes, limits, cookie flags, response headers and WAF exceptions for the application, MCP routes included). The template is not part of this repository: when you choose BunkerWeb, `make_config.py` downloads the release v0.12 archive (`templates-v0.12.zip`) from the GitHub releases of that project, checks it against the SHA-256 pinned in the script, and writes the `bunkerweb-templates/` folder next to the generated compose file. Nothing is downloaded when the stack starts, so the host that runs `make_config.py` needs access to `github.com`. If the download or a check fails, the script says what failed and how to make the folder by hand, keeps the folder it already had and writes no compose file. A folder that already holds the wanted version is kept as it is, with no download, if it passes the same checks as a download (the template file reads and is the `ciso-assistant` template, and it lists at least one config and every config it lists is there) and its files still match its `SHA256SUMS` file. Otherwise it is downloaded again, so changes made by hand in the folder are lost. The script writes `SHA256SUMS` with a downloaded folder, and adds it to a folder made by hand. It also makes a kept folder readable by the BunkerWeb container, which a strict umask prevents. `./docker-compose.sh` stops if the files no longer match it, or if neither `sha256sum` nor `shasum` is installed to check them. The previous folder is kept aside until the new compose file is in place: if writing it fails, the previous folder comes back.

The folder is a BunkerWeb plugin (`plugin.json`, `templates/ciso-assistant.json`, `templates/ciso-assistant/configs/`). The compose file mounts it read-only on the scheduler at `/data/plugins/bunkerweb-templates`, so start the stack with the generated `docker-compose-custom.yml` in this folder, as `./docker-compose.sh` does. Docker Compose refuses to start when the folder is not next to the compose file, for example with the copy of that file at the repository root. Git ignores the folder.

To take a newer release, change `BUNKERWEB_TEMPLATES_TAG` and `BUNKERWEB_TEMPLATES_SHA256` (the SHA-256 of the release's `templates-<tag>.zip`) at the top of `make_config.py`, run the script again, and restart the scheduler (`docker compose -f docker-compose-custom.yml restart bw-scheduler`): a running scheduler does not see the new folder before that. If you moved the compose file out of `config/`, first replace the `bunkerweb-templates` folder beside it with the new one. To fetch the archive from a mirror of the same release, for example on a host with no access to GitHub, set the environment variables `BUNKERWEB_TEMPLATES_URL` and `BUNKERWEB_TEMPLATES_SHA256`, which replace the pinned address and hash.

## Why not other variants? (eg. Nginx)

We chose the proxies that all a TLS by default, even if it's using an internal PKI management system. Feel free to open a PR and submit your flavor and we'll definitely look into it.

## What about kubernetes?

Checkout the helm chart instructions.
