export function plural(n, word, pluralWord = `${word}s`) {
	return `${n} ${n === 1 ? word : pluralWord}`;
}
