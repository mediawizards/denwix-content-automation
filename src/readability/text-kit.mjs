/**
 * Reading English prose: sentences, words and syllables.
 *
 * WHY THIS IS SHARED AND seo-kit.js IS NOT ENOUGH
 *
 * seo-kit.js holds the plumbing every tool needs -- copy, download, status
 * lines, a node builder. This file holds the one piece of real logic that more
 * than one text tool needs and that is genuinely hard to get right: where an
 * English sentence ends. The readability checker and the sentence counter would
 * otherwise carry two copies of that judgement, drift apart, and disagree about
 * the same paragraph on two pages of the same site.
 *
 * WHERE A SENTENCE ENDS
 *
 * A full stop is not the answer. "Dr. Smith flew to Washington D.C. on Jan. 5."
 * is one sentence and a naive split calls it four. Three things decide it here:
 *
 *   1. The token before the stop. A known abbreviation (Dr, Mr, Inc, Jan, eg,
 *      approx) does not end a sentence, and neither does a single letter, which
 *      is what initials are made of.
 *   2. What follows. A sentence ends when the next non-space character opens
 *      something new: a capital letter, a digit, a quote or a bracket. A
 *      lowercase letter after a stop means the stop was inside something.
 *   3. Decimals. "3.5 per cent" has a stop with digits on both sides.
 *
 * None of this is a parser and none of it is perfect. It is measurably better
 * than splitting on /[.!?]/, which is what the numbers on these pages would
 * otherwise be built on.
 *
 * SYLLABLES
 *
 * Counting syllables exactly needs a pronunciation dictionary, which is
 * megabytes. The vowel-group heuristic below is the one every readability
 * implementation uses: count vowel groups, drop a silent final e, never return
 * zero. It is wrong on a small share of words -- "fire" and "queue" among them
 * -- and the formulas that consume it were themselves calibrated on hand counts
 * that disagreed by a word or two. The exceptions list holds the handful of
 * common words the rule gets loudly wrong.
 *
 * SECURITY
 *
 * Nothing here touches the DOM. Every function takes a string and returns data.
 */

/* ------------------------------------------------------------ abbreviations */

/*
 * Words that end in a full stop without ending a sentence. Lowercased, without
 * the stop. Kept to the ones that actually turn up in prose: a longer list
 * costs nothing to read but starts swallowing real sentence ends ("no." and
 * "us." are already borderline and are deliberately absent).
 */
const ABBREVIATIONS = new Set( [
	'mr', 'mrs', 'ms', 'dr', 'prof', 'sr', 'jr', 'st', 'rev', 'hon', 'gen', 'col', 'capt', 'lt', 'sgt',
	'inc', 'ltd', 'llc', 'co', 'corp', 'plc', 'dept', 'est', 'ave', 'blvd', 'rd',
	'jan', 'feb', 'mar', 'apr', 'jun', 'jul', 'aug', 'sep', 'sept', 'oct', 'nov', 'dec',
	'mon', 'tue', 'tues', 'wed', 'thu', 'thur', 'thurs', 'fri', 'sat', 'sun',
	'eg', 'ie', 'etc', 'vs', 'viz', 'cf', 'al', 'approx', 'fig', 'vol', 'ed', 'pp', 'ca',
	'am', 'pm', 'min', 'max', 'sec', 'hr', 'kg', 'km', 'lb', 'oz', 'ft',
] );

/** A letter, in any alphabet, including accented ones. */
const LETTER = /[a-zÀ-ɏͰ-ϿЀ-ӿ\u0600-\u06FF]/i;

/** What can open a sentence: a capital, a digit, a quote or a bracket. */
const OPENER = /[A-Z0-9À-Þ"'‘“(\[¿¡\u0600-\u06FF]/;

/**
 * Split text into sentences.
 *
 * @param {string}  text          The prose.
 * @param {Object}  opts          Options.
 * @param {boolean} opts.abbr     Keep known abbreviations whole. Default true.
 * @param {boolean} opts.bullets  Treat a line with no terminator as a sentence
 *                                of its own -- headings, list items, table
 *                                cells. Default true.
 * @return {string[]} The sentences, trimmed, in order.
 */
export function sentences( text, opts = {} ) {
	const abbr = false !== opts.abbr;
	const bullets = false !== opts.bullets;
	const out = [];

	for ( const block of String( text ).split( /\n{2,}|\r\n\r\n/ ) ) {
		for ( const line of block.split( /\r\n|\r|\n/ ) ) {
			const source = line.trim();

			if ( '' === source ) {
				continue;
			}

			let start = 0;

			for ( let i = 0; i < source.length; i++ ) {
				const ch = source[ i ];

				if ( '.' !== ch && '!' !== ch && '?' !== ch && '…' !== ch && '\u061F' !== ch ) {
					continue;
				}

				// Run past ?!." and closing quotes, so they stay with the sentence.
				let end = i;

				while ( end + 1 < source.length && /[.!?…\u061F"'’”)\]]/.test( source[ end + 1 ] ) ) {
					end++;
				}

				const rest = source.slice( end + 1 );
				const next = rest.replace( /^\s+/, '' );

				// A decimal point, a version number, an ellipsis mid-thought.
				if ( '.' === ch && /\d/.test( source[ i - 1 ] || '' ) && /^\d/.test( rest ) ) {
					continue;
				}

				if ( abbr && '.' === ch ) {
					const before = source.slice( start, i ).match( /([\w.]+)$/ );
					const token = before ? before[ 1 ].replace( /\./g, '' ).toLowerCase() : '';

					// A known abbreviation, or a single letter, which is an initial.
					if ( ABBREVIATIONS.has( token ) || ( 1 === token.length && LETTER.test( token ) ) ) {
						continue;
					}
				}

				// Mid-line, the next thing has to look like a new start.
				if ( '' !== next && ! OPENER.test( next[ 0 ] ) ) {
					continue;
				}

				const piece = source.slice( start, end + 1 ).trim();

				if ( '' !== piece ) {
					out.push( piece );
				}

				start = end + 1;
			}

			const tail = source.slice( start ).trim();

			if ( '' !== tail && ( bullets || /[.!?…\u061F]$/.test( tail ) ) ) {
				out.push( tail );
			}
		}
	}

	return out;
}

/**
 * Split text into words.
 *
 * An apostrophe inside a word keeps it whole ("don't" is one word), a hyphen
 * between letters does too ("well-known"), and a bare number counts. Anything
 * with no letter and no digit in it is not a word.
 */
export function words( text ) {
	return String( text )
		.split( /[\s\u00A0]+/ )
		.map( ( piece ) => piece.replace( /^[^\wÀ-ɏ\u0600-\u06FF]+|[^\wÀ-ɏ\u0600-\u06FF]+$/g, '' ) )
		.filter( ( piece ) => '' !== piece && /[\wÀ-ɏ\u0600-\u06FF]/.test( piece ) );
}

/* ------------------------------------------------------------- syllables */

/* The words the vowel-group rule gets loudly wrong, and their real counts. */
const SYLLABLE_EXCEPTIONS = {
	simile: 3, forever: 3, shoreline: 2, business: 2, colonel: 2, wednesday: 2,
	every: 2, everything: 3, everyone: 3, different: 3, interesting: 4, evening: 2,
	people: 2, little: 2, middle: 2, simple: 2, able: 2, table: 2, purple: 2,
	queue: 1, fire: 1, hour: 1, our: 1, idea: 3, area: 3, being: 2, doing: 2,
	science: 2, ancient: 2, patient: 2, quiet: 2, poem: 2, real: 1, create: 2,
};

/**
 * Syllables in one word.
 *
 * Count vowel groups, drop a silent final e, add one back for a -le ending
 * after a consonant, and never return less than one.
 */
export function syllables( word, lang = 'en' ) {
	if ( 'en' !== lang ) {
		return syllablesIn( word, lang );
	}

	const clean = String( word ).toLowerCase().replace( /[^a-z]/g, '' );

	if ( '' === clean ) {
		return 0;
	}

	if ( SYLLABLE_EXCEPTIONS[ clean ] ) {
		return SYLLABLE_EXCEPTIONS[ clean ];
	}

	if ( clean.length <= 3 ) {
		return 1;
	}

	let work = clean
		.replace( /(?:[^laeiouy]es|[^laeiouy]e)$/, '' )
		.replace( /^y/, '' );

	const groups = work.match( /[aeiouy]{1,2}/g );
	let count = groups ? groups.length : 0;

	// "-le" after a consonant is its own syllable: table, simple, little.
	if ( /[^aeiouy]le$/.test( clean ) ) {
		count++;
	}

	// "-ed" is almost never its own syllable unless it follows t or d.
	if ( /[^td]ed$/.test( clean ) && count > 1 ) {
		count--;
	}

	return Math.max( 1, count );
}

/**
 * Every count the readability formulas need, in one pass.
 *
 * @param {string} text  The prose.
 * @param {Object} opts  Passed through to sentences().
 * @return {Object} Counts and the sentence list, with each sentence's length.
 */
export function measure( text, opts = {} ) {
	const list = sentences( text, opts );
	const all = words( text );

	const lang = opts.lang || 'en';
	let syllableTotal = 0;
	let polysyllables = 0;
	let letters = 0;
	let longWords = 0;

	for ( const word of all ) {
		const count = syllables( word, lang );

		syllableTotal += count;

		if ( count >= 3 ) {
			polysyllables++;
		}

		const size = word.replace( /[^\wÀ-ɏ\u0600-\u06FF]/g, '' ).length;

		letters += size;

		if ( size > 6 ) {
			longWords++;
		}
	}

	const detail = list.map( ( sentence ) => ( {
		text: sentence,
		words: words( sentence ).length,
	} ) );

	return {
		sentences: list.length,
		words: all.length,
		syllables: syllableTotal,
		polysyllables,
		letters,
		longWords,
		lang,
		detail,
	};
}

/* -------------------------------------------------------------- formulas */

/**
 * The five scores, from the counts measure() returned.
 *
 * Each formula is written the way its paper states it, and the source is named
 * beside it rather than in a commit message nobody will find.
 */
export function scores( m ) {
	if ( 0 === m.words || 0 === m.sentences ) {
		return null;
	}

	const wps = m.words / m.sentences;          // Words per sentence.
	const spw = m.syllables / m.words;          // Syllables per word.
	const cpw = m.letters / m.words;            // Characters per word.
	const lang = m.lang || 'en';

	if ( 'en' !== lang ) {
		return easeIn( lang, m, wps, spw );
	}

	return {
		formula: 'Flesch Reading Ease',
		lang: 'en',
		// Flesch, 1948.
		ease: 206.835 - ( 1.015 * wps ) - ( 84.6 * spw ),
		// Kincaid et al., 1975, for the US Navy.
		fk: ( 0.39 * wps ) + ( 11.8 * spw ) - 15.59,
		// Gunning, 1952. "Hard words" here means three syllables or more.
		fog: 0.4 * ( wps + ( 100 * ( m.polysyllables / m.words ) ) ),
		// McLaughlin, 1969. Written for 30 sentences; scaled for any count.
		smog: ( 1.0430 * Math.sqrt( m.polysyllables * ( 30 / m.sentences ) ) ) + 3.1291,
		// Smith and Senter, 1967.
		ari: ( 4.71 * cpw ) + ( 0.5 * wps ) - 21.43,
		wps,
		spw,
	};
}

/** What a Flesch Reading Ease score means, in words rather than by colour. */
export function easeBand( score ) {
	if ( score >= 90 ) {
		return { name: 'Very easy', note: 'Around a 5th-grade reading level. Short sentences, familiar words.', kind: 'ok' };
	}

	if ( score >= 80 ) {
		return { name: 'Easy', note: 'Around a 6th-grade level. Comfortable for almost every reader.', kind: 'ok' };
	}

	if ( score >= 70 ) {
		return { name: 'Fairly easy', note: 'Around a 7th-grade level. A good place for most web writing.', kind: 'ok' };
	}

	if ( score >= 60 ) {
		return { name: 'Plain English', note: 'Around an 8th to 9th-grade level. Wide audiences read this without effort.', kind: 'ok' };
	}

	if ( score >= 50 ) {
		return { name: 'Fairly hard', note: 'Around a 10th to 12th-grade level. Fine for a specialist audience.', kind: 'warn' };
	}

	if ( score >= 30 ) {
		return { name: 'Hard', note: 'University level. Expect readers to slow down or skim.', kind: 'warn' };
	}

	return { name: 'Very hard', note: 'Postgraduate level. Long sentences and long words are doing the damage.', kind: 'bad' };
}

/** A grade number as something a person can picture. */
export function gradeName( grade ) {
	const year = Math.round( grade );

	if ( year <= 6 ) {
		return 'primary school';
	}

	if ( year <= 9 ) {
		return 'lower secondary';
	}

	if ( year <= 12 ) {
		return 'upper secondary';
	}

	if ( year <= 16 ) {
		return 'university';
	}

	return 'postgraduate';
}

/* ---------------------------------------------- other languages (2026-11) */

/*
 * Flesch's formula was fitted to English: its syllable weight assumes English
 * words. Spanish, German, French and Italian each have their own adaptation,
 * fitted to their own words, on the same 0-100 scale. Arabic is written
 * without its short vowels, so syllables cannot be counted from the text;
 * LIX (Björnsson, 1968) needs only sentence length and long words and is used
 * across many languages, and here it is placed on the same 0-100 scale.
 */
const VOWELS = {
	es: /[aeiouáéíóúü]+/g,
	it: /[aeiouàèéìíòóù]+/g,
	fr: /[aeiouyàâäéèêëîïôöùûüœæ]+/g,
	de: /[aeiouyäöü]+/g,
};

/* Two strong vowels side by side are two syllables in Spanish and Italian (ca-er, po-e-ta). */
const STRONG = /[aeoáéíóúàèìòù]{2}/g;

function syllablesIn( word, lang ) {
	const clean = String( word ).toLowerCase();
	const vowels = VOWELS[ lang ];

	if ( ! vowels ) {
		return 1;
	}

	const groups = clean.match( vowels );

	if ( ! groups ) {
		return /\d/.test( clean ) ? 1 : 0;
	}

	let count = groups.length;

	if ( 'es' === lang || 'it' === lang ) {
		for ( const group of groups ) {
			count += ( group.match( STRONG ) || [] ).length;
		}
	}

	// A final silent e (or -es) in French: "table", "pages".
	if ( 'fr' === lang && count > 1 && /[^aeiouyéè]es?$/.test( clean ) ) {
		count--;
	}

	return Math.max( 1, count );
}

function easeIn( lang, m, wps, spw ) {
	const base = { lang, fk: null, fog: null, smog: null, ari: null, wps, spw };

	switch ( lang ) {
		case 'es':
			// Szigriszt-Pazos, 1993 (the INFLESZ scale), for Spanish.
			return { ...base, formula: 'Szigriszt-Pazos (INFLESZ)', ease: 206.835 - ( 62.3 * spw ) - wps };
		case 'de':
			// Amstad, 1978, for German.
			return { ...base, formula: 'Amstad', ease: 180 - wps - ( 58.5 * spw ) };
		case 'fr':
			// Kandel and Moles, 1958, for French.
			return { ...base, formula: 'Kandel & Moles', ease: 207 - ( 1.015 * wps ) - ( 73.6 * spw ) };
		case 'it':
			// Franchini's Flesch-Vacca, 1972, for Italian.
			return { ...base, formula: 'Flesch-Vacca', ease: 217 - ( 1.3 * wps ) - ( 60 * spw ) };
		case 'ar': {
			// LIX = words per sentence + percent of words over six letters.
			// 20 or less reads as 100, each LIX point above it costs two.
			const lix = wps + ( 100 * ( m.longWords / m.words ) );

			return { ...base, formula: 'LIX', lix, ease: 100 - ( 2 * ( lix - 20 ) ) };
		}
	}

	return { ...base, formula: 'Flesch Reading Ease', ease: 206.835 - ( 1.015 * wps ) - ( 84.6 * spw ) };
}

const STOPWORDS = {
	en: [ 'the', 'and', 'of', 'to', 'is', 'that', 'with', 'for', 'you', 'it', 'this', 'are' ],
	es: [ 'el', 'los', 'las', 'que', 'y', 'en', 'una', 'por', 'para', 'con', 'es', 'del' ],
	de: [ 'der', 'die', 'das', 'und', 'ist', 'nicht', 'mit', 'ein', 'eine', 'zu', 'den', 'auf' ],
	fr: [ 'le', 'les', 'et', 'des', 'est', 'une', 'pour', 'dans', 'avec', 'pas', 'du', 'vous' ],
	it: [ 'il', 'gli', 'che', 'di', 'è', 'una', 'per', 'con', 'non', 'sono', 'della', 'il' ],
};

/** The language the text is written in: Arabic by its script, the rest by their commonest small words. */
export function detectLang( text, fallback = 'en' ) {
	const sample = String( text ).slice( 0, 20000 );
	const arabic = ( sample.match( /[\u0600-\u06FF]/g ) || [] ).length;
	const latin = ( sample.match( /[A-Za-zÀ-ɏ]/g ) || [] ).length;

	if ( arabic > latin ) {
		return 'ar';
	}

	const counts = {};

	for ( const w of sample.toLowerCase().split( /[^a-zà-ɏ]+/ ) ) {
		for ( const lang in STOPWORDS ) {
			if ( STOPWORDS[ lang ].includes( w ) ) {
				counts[ lang ] = ( counts[ lang ] || 0 ) + 1;
			}
		}
	}

	let best = '';

	for ( const lang in counts ) {
		if ( ! best || counts[ lang ] > counts[ best ] ) {
			best = lang;
		}
	}

	return best && counts[ best ] >= 3 ? best : ( STOPWORDS[ fallback ] || 'ar' === fallback ? fallback : 'en' );
}

/** The language's own name, shown beside the formula. */
export const LANG_NAME = { en: 'English', es: 'Español', de: 'Deutsch', fr: 'Français', it: 'Italiano', ar: 'العربية' };
