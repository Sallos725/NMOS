// @vitest-environment happy-dom
// Cross-language HTML / safeFragment contract test (PHASE-73 W1-4).
// Reads real sidecar-rendered embedded panel HTML from fixtures/unit/panel-html-contract-v1.json
// and verifies safeFragment() drops zero elements and strips zero attributes.

import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { ACTS, safeFragment } from '../src/inspector';

interface ContractDoc {
  schema: {
    version: number;
    tags: string[];
    acts: string[];
    section_id_regex: string;
    repair_kinds: string[];
    bulk_kinds: string[];
    attributes: string[];
  };
  fragments: Record<string, string>;
}

const contract: ContractDoc = JSON.parse(
  readFileSync(resolve(process.cwd(), '../../fixtures/unit/panel-html-contract-v1.json'), 'utf8'),
);

function snapshotTree(root: ParentNode): Array<{ tag: string; attrs: Array<[string, string]> }> {
  const out: Array<{ tag: string; attrs: Array<[string, string]> }> = [];
  const walk = (node: Node): void => {
    for (const child of Array.from(node.childNodes)) {
      if (child.nodeType !== Node.ELEMENT_NODE) continue;
      const el = child as Element;
      const attrs = Array.from(el.attributes)
        .map((a): [string, string] => [a.name, a.value])
        .sort((a, b) => a[0].localeCompare(b[0]));
      out.push({ tag: el.nodeName, attrs });
      walk(el);
    }
  };
  walk(root);
  return out;
}

describe('panel HTML / safeFragment cross-language contract', () => {
  it('matches schema ACTS allowlist', () => {
    expect(Array.from(ACTS).sort()).toEqual(contract.schema.acts);
  });

  it('retains every element and attribute of every sidecar-rendered embedded fragment', () => {
    const names = Object.keys(contract.fragments);
    expect(names.length).toBeGreaterThanOrEqual(15);

    for (const [name, html] of Object.entries(contract.fragments)) {
      const raw = document.createElement('template');
      raw.innerHTML = html;
      const before = snapshotTree(raw.content);
      const after = snapshotTree(safeFragment(html));

      expect(after.length, `${name}: safeFragment dropped elements`).toBe(before.length);
      for (let i = 0; i < before.length; i++) {
        expect(after[i]!.tag, `${name}[${i}] tag mismatch`).toBe(before[i]!.tag);
        expect(after[i]!.attrs, `${name}[${i}] <${before[i]!.tag}> stripped attributes`).toEqual(before[i]!.attrs);
      }
    }
  });

  it('preserves the 4 previously dropped constructs (<pre>, <strong>, #s-takes_part/#s-found_out, aria-hidden="true")', () => {
    const joined = Object.values(contract.fragments).join('\n');
    const frag = safeFragment(joined);
    expect(frag.querySelector('pre')).not.toBeNull();
    expect(frag.querySelector('strong')).not.toBeNull();
    expect(frag.querySelector('#s-takes_part')).not.toBeNull();
    expect(frag.querySelector('#s-found_out')).not.toBeNull();
    expect(frag.querySelector('[aria-hidden="true"]')).not.toBeNull();
  });

  it('still strips malicious tags, event handlers, javascript: hrefs, and arbitrary style/aria-hidden values', () => {
    const hostile = [
      '<div onclick="alert(1)" style="color:red" aria-hidden="false" id="s-bad-id!">',
      '<script>alert(1)</script><img src="x" onerror="alert(1)">',
      '<a href="javascript:alert(1)" data-act="evil">bad</a>',
      '<strong title="ok">safe</strong><pre>code</pre>',
      '</div>',
    ].join('');
    const frag = safeFragment(hostile);
    expect(frag.querySelector('script')).toBeNull();
    expect(frag.querySelector('img')).toBeNull();
    const div = frag.querySelector('div')!;
    expect(div.getAttribute('onclick')).toBeNull();
    expect(div.getAttribute('style')).toBeNull();
    expect(div.getAttribute('aria-hidden')).toBeNull();
    expect(div.getAttribute('id')).toBeNull();
    const a = frag.querySelector('a')!;
    expect(a.getAttribute('href')).toBeNull();
    expect(a.getAttribute('data-act')).toBeNull();
    expect(frag.querySelector('strong')?.textContent).toBe('safe');
    expect(frag.querySelector('pre')?.textContent).toBe('code');
  });
});
