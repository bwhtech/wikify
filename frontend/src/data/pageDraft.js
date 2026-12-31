// AppShell builds the page again when the window passes the phone width, for example when a phone is
// turned. Unsaved text waits here for the new editor.
let draft = null;

export function keepDraft(value) {
	draft = value;
}

export function hasDraft(page) {
	return draft?.page === page;
}

export function takeDraft(page) {
	const found = hasDraft(page) ? draft : null;
	draft = null;
	return found;
}
