// Sandbox entrypoint (program/v1, Node 22, standard library only).
// Copies PREDICTED.json byte-for-byte from the repository root (/bot)
// to /output/PREDICTED.json. The live bot is python/main.py.

import { copyFileSync, mkdirSync } from 'node:fs';
import { join } from 'node:path';

const botDir = process.env.MAKEFUN_BOT_DIR ?? '/bot';
const outputDir = process.env.MAKEFUN_OUTPUT_DIR ?? '/output';

mkdirSync(outputDir, { recursive: true });
try {
  copyFileSync(join(botDir, 'PREDICTED.json'), join(outputDir, 'PREDICTED.json'));
} catch (err) {
  console.error(`cannot copy PREDICTED.json from ${botDir}: ${(err as Error).message}`);
  process.exit(1);
}
