#!/usr/bin/env tsx

import { readdirSync, readFileSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const docsListFile = fileURLToPath(import.meta.url);
const docsListDir = dirname(docsListFile);
const repoDir = docsListDir.includes('$bunfs') ? process.cwd() : join(docsListDir, '..');
const DOCS_DIR = join(repoDir, 'docs');

const EXCLUDED_DIRS = new Set(['archive', 'research']);

function parseYamlScalar(raw: string): string | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  if (
    (trimmed.startsWith('"') && trimmed.endsWith('"') && trimmed.length >= 2) ||
    (trimmed.startsWith("'") && trimmed.endsWith("'") && trimmed.length >= 2)
  ) {
    const inner = trimmed.slice(1, -1).trim();
    return inner.length > 0 ? inner : null;
  }
  const lower = trimmed.toLowerCase();
  if (lower === 'null' || lower === '~') {
    return null;
  }
  return trimmed;
}

function parseYamlFlowList(inline: string): { items: string[]; hasInvalid: boolean } {
  const inner = inline.slice(1, -1).trim();
  if (!inner) return { items: [], hasInvalid: false };
  const rawItems: string[] = [];
  let cur = '';
  let quote: '"' | "'" | null = null;
  let escaped = false;
  for (let i = 0; i < inner.length; i += 1) {
    const ch = inner[i];
    if (escaped) {
      cur += ch;
      escaped = false;
      continue;
    }
    if (ch === '\\' && quote === '"') {
      cur += ch;
      escaped = true;
      continue;
    }
    if ((ch === '"' || ch === "'") && quote === null) {
      quote = ch;
      cur += ch;
      continue;
    }
    if (ch === quote) {
      quote = null;
      cur += ch;
      continue;
    }
    if (ch === ',' && quote === null) {
      rawItems.push(cur);
      cur = '';
      continue;
    }
    cur += ch;
  }
  rawItems.push(cur);
  const items: string[] = [];
  let hasInvalid = quote !== null;
  for (const part of rawItems) {
    const parsed = parseYamlScalar(part);
    if (parsed === null) {
      hasInvalid = true;
    } else {
      items.push(parsed);
    }
  }
  return { items, hasInvalid };
}

function walkMarkdownFiles(dir: string, base: string = dir): string[] {
  const entries = readdirSync(dir, { withFileTypes: true });
  const files: string[] = [];
  for (const entry of entries) {
    if (entry.name.startsWith('.')) {
      continue;
    }
    const fullPath = join(dir, entry.name);
    if (entry.isDirectory()) {
      if (EXCLUDED_DIRS.has(entry.name)) {
        continue;
      }
      files.push(...walkMarkdownFiles(fullPath, base));
    } else if (entry.isFile() && entry.name.endsWith('.md')) {
      files.push(relative(base, fullPath));
    }
  }
  return files.sort((a, b) => a.localeCompare(b));
}

function extractMetadata(fullPath: string): {
  summary: string | null;
  readWhen: string[];
  error?: string;
} {
  const content = readFileSync(fullPath, 'utf8');

  const normalizedContent = content.replace(/\r\n/g, '\n');

  if (!normalizedContent.startsWith('---\n')) {
    return { summary: null, readWhen: [], error: 'missing front matter' };
  }

  const closeMatch = /\n---(?:\n|$)/.exec(normalizedContent.slice(3));
  if (!closeMatch) {
    return { summary: null, readWhen: [], error: 'unterminated front matter' };
  }

  const endIndex = 3 + closeMatch.index;
  const frontMatter = normalizedContent.slice(4, endIndex);
  const lines = frontMatter.split('\n');

  let summaryLine: string | null = null;
  const readWhen: string[] = [];
  let hasEmptyReadWhen = false;
  let collectingField: 'read_when' | null = null;

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    const isIndented = rawLine.length > 0 && /^\s/.test(rawLine);

    if (!isIndented && rawLine.startsWith('summary:')) {
      summaryLine = rawLine;
      collectingField = null;
      continue;
    }

    if (!isIndented && rawLine.startsWith('read_when:')) {
      collectingField = 'read_when';
      const inline = rawLine.slice('read_when:'.length).trim();
      if (inline.startsWith('[') && inline.endsWith(']')) {
        const parsed = parseYamlFlowList(inline);
        if (parsed.hasInvalid) {
          hasEmptyReadWhen = true;
        }
        readWhen.push(...parsed.items);
      }
      continue;
    }

    if (collectingField === 'read_when') {
      if (trimmed === '-' || trimmed.startsWith('- ')) {
        const hint = parseYamlScalar(trimmed.slice(1));
        if (hint) {
          readWhen.push(hint);
        } else {
          hasEmptyReadWhen = true;
        }
      } else if (trimmed === '') {
      } else if (!isIndented) {
        collectingField = null;
      }
    }
  }

  if (!summaryLine) {
    return { summary: null, readWhen, error: 'summary key missing' };
  }

  const summaryValue = summaryLine.slice('summary:'.length).trim();
  const normalized = summaryValue
    .replace(/^['"]|['"]$/g, '')
    .replace(/\s+/g, ' ')
    .trim();

  if (!normalized) {
    return { summary: null, readWhen, error: 'summary is empty' };
  }

  if (hasEmptyReadWhen) {
    return { summary: normalized, readWhen, error: 'read_when contains empty item' };
  }

  if (readWhen.length === 0) {
    return { summary: normalized, readWhen, error: 'read_when key missing or empty' };
  }

  return { summary: normalized, readWhen };
}

const checkMode = process.argv.includes('--check');

if (!checkMode) {
  console.log('Listing all markdown files in docs folder:');
}

const markdownFiles = walkMarkdownFiles(DOCS_DIR);
const failures: string[] = [];

for (const relativePath of markdownFiles) {
  const fullPath = join(DOCS_DIR, relativePath);
  const { summary, readWhen, error } = extractMetadata(fullPath);
  if (summary && !error) {
    if (!checkMode) {
      console.log(`${relativePath} - ${summary}`);
      if (readWhen.length > 0) {
        console.log(`  Read when: ${readWhen.join('; ')}`);
      }
    }
  } else {
    const reason = error ? ` - [${error}]` : '';
    failures.push(`${relativePath}${reason}`);
    if (!checkMode) {
      console.log(`${relativePath}${reason}`);
    }
  }
}

if (checkMode) {
  if (failures.length > 0) {
    console.error('Docs missing valid front matter:');
    for (const item of failures) {
      console.error(`  - ${item}`);
    }
    process.exit(1);
  }
  console.log(`Validated front matter across ${markdownFiles.length} docs.`);
} else {
  console.log(
    '\nReminder: keep docs up to date as behavior changes. When your task matches any "Read when" hint above, read that doc before coding, and suggest new coverage when it is missing.'
  );
}
