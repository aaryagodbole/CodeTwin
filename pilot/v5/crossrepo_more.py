"""Study v5, across repositories: further library -> client pairs, run with the collector of crossrepo_collect.py.

Kept in its own file so that adding pairs does not restart the collection of the first five pairs. The only
per-ecosystem part is how the client is built against the library's working tree (data below).

Usage: python crossrepo_more.py --pair werkzeug-flask --commits 40 --shard 0/8 --out data
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import crossrepo_collect as X  # noqa: E402

PIP = lambda: [("client", ["pip", "install", "-q", "--no-deps", "-e", "{lib}"])]  # noqa: E731

MORE = {
    "werkzeug-flask": {"lib": "https://github.com/pallets/werkzeug", "client": "https://github.com/pallets/flask",
                       "lib_lang": "python", "client_lang": "python", "max_tests": 60,
                       "client_setup": [["pip", "install", "-q", "-e", "."]], "swap": PIP()},
    "urllib3-requests": {"lib": "https://github.com/urllib3/urllib3", "client": "https://github.com/psf/requests",
                         "lib_lang": "python", "client_lang": "python", "max_tests": 60,
                         "client_setup": [["pip", "install", "-q", "-e", "."], ["pip", "install", "-q", "pytest-httpbin", "trustme"]],
                         "swap": PIP()},
    "attrs-cattrs": {"lib": "https://github.com/python-attrs/attrs", "client": "https://github.com/python-attrs/cattrs",
                     "lib_lang": "python", "client_lang": "python", "max_tests": 60,
                     "client_setup": [["pip", "install", "-q", "-e", "."], ["pip", "install", "-q", "hypothesis", "immutables"]],
                     "swap": PIP()},
    "pflag-cobra": {"lib": "https://github.com/spf13/pflag", "client": "https://github.com/spf13/cobra",
                    "lib_lang": "go", "client_lang": "go", "max_tests": 60,
                    "swap": [("client", ["go", "mod", "edit", "-replace", "github.com/spf13/pflag={lib}"]),
                             ("client", ["go", "mod", "tidy"])]},
    "psr7-guzzle": {"lib": "https://github.com/guzzle/psr7", "client": "https://github.com/guzzle/guzzle",
                    "lib_lang": "php", "client_lang": "php", "max_tests": 60,
                    # the path repository takes its version from the library's composer.json, so a version inside
                    # the client's constraint is written there for the install and restored afterwards
                    "client_setup": [["python", "-c", "import json,sys; p=sys.argv[1]+'/composer.json'; "
                                      "d=json.load(open(p)); d['version']='2.99.0'; "
                                      "json.dump(d, open(p, 'w'), indent=4)", "{lib}"],
                                     ["composer", "config", "repositories.psr7",
                                      '{"type": "path", "url": "{lib}", "options": {"symlink": true}}'],
                                     ["composer", "require", "guzzlehttp/psr7:2.99.0", "--no-interaction", "-W"],
                                     ["git", "-C", "{lib}", "checkout", "--", "composer.json"]],
                    "swap": []},
    "rack-sinatra": {"lib": "https://github.com/rack/rack", "client": "https://github.com/sinatra/sinatra",
                     "lib_lang": "ruby", "client_lang": "ruby", "max_tests": 60,
                     "gemfile_override": "rack",
                     "client_setup": [["bundle", "install", "--jobs", "4"]], "swap": []},
    "serilog-console": {"lib": "https://github.com/serilog/serilog",
                        "client": "https://github.com/serilog/serilog-sinks-console",
                        "lib_lang": "csharp", "client_lang": "csharp", "max_tests": 60,
                        "client_setup": [["dotnet", "remove", "src/Serilog.Sinks.Console/Serilog.Sinks.Console.csproj",
                                          "package", "Serilog"],
                                         ["dotnet", "add", "src/Serilog.Sinks.Console/Serilog.Sinks.Console.csproj",
                                          "reference", "{lib}/src/Serilog/Serilog.csproj"]],
                        "swap": []},
    # across languages: the Go bundler esbuild and the TypeScript bundler tsup, whose core calls esbuild. (vite
    # was tried first; at the cutoff it bundles with rolldown and esbuild is only an optional peer dependency.)
    # esbuild's JavaScript API refuses a binary of another version, so both the binary and the npm package are
    # built from the library's working tree, and the client's esbuild package is linked to that build.
    "esbuild-tsup": {"lib": "https://github.com/evanw/esbuild", "client": "https://github.com/egoist/tsup",
                     "lib_lang": "go", "client_lang": "javascript", "max_tests": 60,
                     "client_setup": [["pnpm", "install", "--frozen-lockfile"],
                                      ["pnpm", "install", "--frozen-lockfile", "--dir", "test"],
                                      ["pnpm", "run", "build"],
                                      # 47326415789: tsup does not install vitest's coverage provider, and the
                                      # runner asks for per-test coverage; add the one matching its vitest
                                      ["sh", "-c", "pnpm add -D -w @vitest/coverage-v8@$(node -p "
                                                   "\"require('vitest/package.json').version\")"],
                                      ["rm", "-rf", "node_modules/esbuild"],
                                      ["ln", "-s", "{lib}/npm/esbuild", "node_modules/esbuild"]],
                     "swap": [("lib", ["make", "esbuild"]),
                              ("lib", ["node", "scripts/esbuild.js", "npm/esbuild/package.json", "--version"]),
                              ("lib", ["node", "scripts/esbuild.js", "./esbuild", "--neutral"])],
                     "client_env": {"ESBUILD_BINARY_PATH": "{lib}/esbuild"}},
}
# tsup declares pnpm as its package manager in devEngines, so npm (npx) refuses to run its tools (as for h3)
MORE["esbuild-tsup"]["client_runner"] = {
    "test_command": "pnpm exec vitest run --coverage.enabled=true --coverage.provider=v8 "
                    "--coverage.reporter=lcov --coverage.reportsDirectory={cov_dir} {test}"}

# serde-json (collected by study-v5-xrepo.yml) wrote its [patch] lines with doubled braces, which Pair.fmt does
# not unescape, so Cargo.toml was invalid and no client test ran; it is collected again here with single braces
SERDE_PATCH = ['serde = { path = "{lib}/serde" }', 'serde_derive = { path = "{lib}/serde_derive" }']
# 47326415789: at the cutoff serde_json depends on serde_core (split out of serde in 1.0.220, present in all 40
# library commits); left unpatched it came from crates.io, whose serde_core 1.0.229 pins serde_derive =1.0.229 and
# conflicted with the patched serde_derive, so no client test built. Patch serde_core too, and resolve afresh for
# every library commit, because the library's version changes along the history.
SERDE_PATCH.append('serde_core = { path = "{lib}/serde_core" }')

_orig_adapter = X.Pair.adapter


def adapter(self, which):
    runner = self.spec.get(f"{which}_runner")
    if not runner:
        return _orig_adapter(self, which)
    repo = self.lib if which == "lib" else self.client
    lang = self.spec[f"{which}_lang"]
    return X.MC.make_adapter(repo, {"toml": {"project": {"languages": [lang]}, "runner": dict(runner)}},
                             self.timeout)

_orig_setup = X.Pair.setup


def setup(self):
    # the setup commands may name the library's folder
    spec = self.spec
    for key in ("lib_setup", "client_setup"):
        if key in spec:
            spec[key] = [[self.fmt(c) for c in cmd] for cmd in spec[key]]
    if spec.get("gemfile_override"):
        gem = spec["gemfile_override"]
        gf = self.client / "Gemfile"
        text = gf.read_text(encoding="utf-8")
        text = re.sub(rf"^\s*gem\s+['\"]{gem}['\"].*$", "", text, flags=re.M)
        gf.write_text(text + f'\ngem "{gem}", path: "{self.lib}"\n', encoding="utf-8")
    _orig_setup(self)


X.Pair.setup = setup
X.Pair.adapter = adapter
X.PAIRS.update(MORE)
X.PAIRS["serde-json"]["cargo_patch"] = SERDE_PATCH
X.PAIRS["serde-json"]["swap"] = [("client", ["rm", "-f", "Cargo.lock"])]
# jackson (47279717214): -D in MAVEN_OPTS is a JVM system property, which the POM's own jackson.version.core
# overrides, so databind kept the released core and no library mutant reached it (65 of 65 survived). MAVEN_ARGS
# passes it as a command-line (user) property, which wins over the POM.
X.PAIRS["jackson"]["client_env"] = {"MAVEN_ARGS": "-Djackson.version.core={libver}"}
# yargs-parser (47279717214): a mutant is often not type-correct, tsc then exits non-zero (it still emits), and
# 54 of 57 mutants were recorded as build failures; npm's pack of the library also ran tsc again via "prepare"
# 47326415789: yargs-parser commits no package-lock.json, so `npm ci` refused (EUSAGE) and the swap failed for 34
# of 40 changes; install from package.json instead
# 47379886648: without a lockfile, npm resolves today's typescript-eslint, whose eslint peer conflicts with the
# library's old @typescript-eslint/eslint-plugin; the linters play no part in building the library
NPM_LIB_INSTALL = ["npm", "install", "--no-audit", "--no-fund", "--ignore-scripts", "--no-package-lock",
                   "--legacy-peer-deps"]
X.PAIRS["yargsparser-yargs"]["lib_setup"] = [NPM_LIB_INSTALL]
X.PAIRS["yargsparser-yargs"]["swap"] = [
    ("lib", NPM_LIB_INSTALL),
    ("lib", ["sh", "-c", "rm -rf build && (npx tsc; test -f build/lib/index.js)"]),
    ("client", ["npm", "install", "--no-save", "--no-audit", "--no-fund", "--install-links", "--ignore-scripts",
                "{lib}"])]

if __name__ == "__main__":
    X.main()
