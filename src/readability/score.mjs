// Same scoring as https://denwix.com/readability-score-checker/ : text-kit.mjs is a straight copy of the
// site's assets/js/text-kit.js. Reads plain text on stdin, prints one JSON line.
import { measure, scores, easeBand } from './text-kit.mjs';

let text = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', (c) => { text += c; });
process.stdin.on('end', () => {
	const limit = Number(process.argv[2]) || 25;
	const m = measure(text, { bullets: true, lang: 'en' });
	const s = scores(m);
	if (!s) {
		process.stdout.write(JSON.stringify({ ok: false, words: m.words, sentences: m.sentences }));
		return;
	}
	const band = easeBand(s.ease);
	const long = m.detail.filter((d) => d.words > limit).sort((a, b) => b.words - a.words);
	process.stdout.write(JSON.stringify({
		ok: true, ease: s.ease, band: band.name, kind: band.kind, fk: s.fk, fog: s.fog, smog: s.smog, ari: s.ari,
		wps: s.wps, spw: s.spw, words: m.words, sentences: m.sentences,
		poly_pct: m.words ? (100 * m.polysyllables) / m.words : 0,
		long: long.map((d) => ({ words: d.words, text: d.text })),
	}));
});
