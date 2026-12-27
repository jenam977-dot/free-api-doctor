"""free-api-doctor command line."""
from __future__ import annotations

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor

from . import __version__
from .core import (Provider, check_provider, load_env_file, providers_from_config,
                   providers_from_env, render_json, render_markdown, render_table)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="free-api-doctor",
        description="Check many OpenAI-compatible providers at once: which keys/models work right now?")
    p.add_argument("--config", help="providers .toml or .json file (see examples/)")
    p.add_argument("--env-file", action="append", default=[], metavar="PATH",
                   help="read keys from a .env file (repeatable); real environment wins")
    p.add_argument("--provider", action="append", default=[],
                   help="name=base_url (repeatable); key from <NAME>_API_KEY env if set")
    p.add_argument("--model", default="", help="model to ping (default: first from /models)")
    p.add_argument("--no-chat", action="store_true", help="only check /models")
    p.add_argument("--timeout", type=float, default=15.0)
    p.add_argument("--format", choices=["table", "json", "markdown"], default="table")
    p.add_argument("--strict", action="store_true", help="exit 1 unless every provider is OK")
    p.add_argument("--version", action="version", version=__version__)
    args = p.parse_args(argv)

    import os
    env = dict(os.environ)
    for env_path in args.env_file:
        try:
            for key, value in load_env_file(env_path).items():
                env.setdefault(key, value)  # real environment always wins
        except OSError as e:
            print(f"Cannot read env file {env_path}: {e.strerror or e}", file=sys.stderr)
            return 2
    providers: list[Provider] = []
    if args.config:
        providers += providers_from_config(args.config, env=env)
    for spec in args.provider:
        name, _, base = spec.partition("=")
        providers.append(Provider(name=name, base_url=base,
                                  api_key=env.get(f"{name.upper()}_API_KEY", ""),
                                  model=args.model))
    if not providers:
        providers = providers_from_env(env)
        for prov in providers:
            prov.model = prov.model or args.model
    if not providers:
        hint = " Keys in a .env file? Add --env-file .env." if os.path.exists(".env") else ""
        print("No providers found. Set a known key env var (e.g. GROQ_API_KEY), "
              "use --config, or --provider name=https://.../v1." + hint, file=sys.stderr)
        return 2

    with ThreadPoolExecutor(max_workers=min(8, len(providers))) as pool:
        results = list(pool.map(
            lambda prov: check_provider(prov, timeout=args.timeout, chat=not args.no_chat),
            providers))

    print({"table": render_table, "json": render_json,
           "markdown": render_markdown}[args.format](results))
    ok = sum(r.ok for r in results)
    if args.strict:
        return 0 if ok == len(results) else 1
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
