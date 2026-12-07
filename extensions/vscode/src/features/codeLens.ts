// F2 CodeLens: show "CodeTwin · used by 3 · 2 tests · 0 unknown" above every function and class.
// Click opens the impact graph. Data comes from `codetwin graph --json` via loadGraph (cached).
import * as path from "path";
import * as vscode from "vscode";
import { Ctx } from "../context";
import { GraphTarget, loadGraph, relPath } from "./impactPanel";
import { Feature } from "./types";

const LENS_KINDS = new Set([
  vscode.SymbolKind.Function,
  vscode.SymbolKind.Method,
  vscode.SymbolKind.Constructor,
  vscode.SymbolKind.Class,
]);

class ImpactLens extends vscode.CodeLens {
  constructor(range: vscode.Range, readonly target: GraphTarget) {
    super(range);
  }
}

type DocOrInfoSymbol = vscode.DocumentSymbol | vscode.SymbolInformation;

function collectSymbols(
  symbols: DocOrInfoSymbol[],
  file: string,
  out: ImpactLens[] = []
): ImpactLens[] {
  for (const s of symbols) {
    if ("range" in s) {
      if (LENS_KINDS.has(s.kind)) {
        out.push(
          new ImpactLens(s.selectionRange, {
            file,
            start: s.range.start.line + 1,
            end: s.range.end.line + 1,
          })
        );
      }
      if (s.children?.length) {
        collectSymbols(s.children, file, out);
      }
    } else if (LENS_KINDS.has(s.kind)) {
      const r = s.location.range;
      out.push(
        new ImpactLens(r, {
          file,
          start: r.start.line + 1,
          end: r.end.line + 1,
        })
      );
    }
  }
  return out;
}

export const codeLens: Feature = {
  id: "codeLens",
  activate(ctx: Ctx) {
    const emitter = new vscode.EventEmitter<void>();

    const provider: vscode.CodeLensProvider<ImpactLens> = {
      onDidChangeCodeLenses: emitter.event,

      async provideCodeLenses(
        doc: vscode.TextDocument,
        token: vscode.CancellationToken
      ): Promise<ImpactLens[]> {
        if (
          !vscode.workspace
            .getConfiguration("codetwin")
            .get<boolean>("codelens", true) ||
          !ctx.configured()
        ) {
          return [];
        }
        const cwd = ctx.root();
        if (!cwd) {
          return [];
        }
        const file = relPath(cwd, doc);
        if (!file || file.startsWith("..") || path.isAbsolute(file)) {
          return [];
        }

        let symbols: DocOrInfoSymbol[] | undefined;
        try {
          symbols = await vscode.commands.executeCommand<DocOrInfoSymbol[]>(
            "vscode.executeDocumentSymbolProvider",
            doc.uri
          );
        } catch {
          return [];
        }
        if (token.isCancellationRequested || !symbols?.length) {
          return [];
        }
        return collectSymbols(symbols, file);
      },

      async resolveCodeLens(
        lens: ImpactLens,
        token: vscode.CancellationToken
      ): Promise<ImpactLens> {
        const cwd = ctx.root();
        if (!cwd || token.isCancellationRequested) {
          return lens;
        }
        try {
          const v = await loadGraph(cwd, lens.target);
          lens.command = {
            title: `CodeTwin · ${v.summary}`,
            command: "codetwin.showImpactGraph",
            arguments: [lens.target],
          };
        } catch {
          lens.command = {
            title: "CodeTwin · no evidence yet (run codetwin record)",
            command: "",
          };
        }
        return lens;
      },
    };

    ctx.extension.subscriptions.push(
      emitter,
      vscode.languages.registerCodeLensProvider({ scheme: "file" }, provider),
      ctx.onDidDecide(() => emitter.fire()),
      vscode.workspace.onDidSaveTextDocument(() => emitter.fire()),
      vscode.workspace.onDidChangeConfiguration((e) => {
        if (e.affectsConfiguration("codetwin.codelens")) {
          emitter.fire();
        }
      })
    );
  },
};
