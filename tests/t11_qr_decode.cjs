// Copyright 2026 Zangle
// SPDX-License-Identifier: Apache-2.0
// H2 helper: decode a QR from raw RGBA bytes using the vendored jsQR library.
const fs = require("fs");
const jsQR = require("./vendor/jsQR.js");

const width = Number(process.argv[2]);
const height = Number(process.argv[3]);
const raw = fs.readFileSync(0);
if (!width || !height || raw.length !== width * height * 4) {
  console.error(`bad input: width=${width} height=${height} bytes=${raw.length}`);
  process.exit(2);
}
const pixels = new Uint8ClampedArray(raw.buffer, raw.byteOffset, raw.byteLength);
const result = jsQR(pixels, width, height, { inversionAttempts: "attemptBoth" });
process.stdout.write(JSON.stringify({ data: result ? result.data : null }));
