import { reactive } from "vue";

export const agentPanel = reactive({ open: false, draft: null, attachment: null });

export function askAgent(draft, attachment = null) {
	agentPanel.attachment = attachment;
	agentPanel.draft = draft;
	agentPanel.open = true;
}
