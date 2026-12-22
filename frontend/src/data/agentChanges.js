import { onMounted, onUnmounted } from "vue";
import { useDebounceFn } from "@vueuse/core";
import { useSocket } from "@/socket";

// Runs `refresh` after the assistant changes something. It may make many changes in one answer,
// so changes close together refresh once.
export function useAgentChanges(refresh) {
	const socket = useSocket();
	const onChange = useDebounceFn(refresh, 300, { maxWait: 2000 });
	onMounted(() => socket?.on("wikify_agent_mutation", onChange));
	onUnmounted(() => socket?.off("wikify_agent_mutation", onChange));
}
