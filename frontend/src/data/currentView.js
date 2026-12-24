// What the user has open, for the agent's current_view tool. Each page and pane on screen gives
// its own part, read at the moment the agent asks, so nothing here can go stale.
import { onScopeDispose } from "vue";
import { call } from "frappe-ui";

// Every open Wikify tab hears the agent and the first answer wins, so the tab in use goes first.
const VISIBLE_DELAY = 500;
const HIDDEN_DELAY = 1500;

const parts = new Set();

export function useCurrentView(read) {
	parts.add(read);
	onScopeDispose(() => parts.delete(read));
}

export async function answerCurrentView({ session, token }) {
	if (!document.hasFocus()) {
		const delay = document.hidden ? HIDDEN_DELAY : VISIBLE_DELAY;
		await new Promise((resolve) => setTimeout(resolve, delay));
	}
	const view = Object.assign({}, ...[...parts].map((read) => read()));
	try {
		await call("wikify.api.assistant.answer_current_view", { session, token, ...view });
	} catch (error) {
		console.error("Could not tell the assistant what is open", error);
	}
}
