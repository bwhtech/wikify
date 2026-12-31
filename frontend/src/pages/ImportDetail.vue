<script setup>
import { computed, ref, watch, onMounted, onUnmounted } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
	Badge,
	Button,
	Dropdown,
	Skeleton,
	Tabs,
	dialog,
	toast,
	useCall,
	useDoc,
} from "frappe-ui";
import AppPageHeader from "@/components/AppPageHeader.vue";
import { useDocRooms, useSocket } from "@/socket";
import { displayStatus, statusTheme, isActive, isCancelled } from "@/utils/status";
import { confirmDeleteDocument } from "@/utils/deleteDocument";
import { errorText } from "@/utils/format";
import OverviewTab from "@/components/OverviewTab.vue";
import PublishDialog from "@/components/PublishDialog.vue";
import RawLogDialog from "@/components/activity/RawLogDialog.vue";
import ReviewWorkspace from "@/components/workspace/ReviewWorkspace.vue";
import { useRemainingWork } from "@/composables/useRemainingWork";
import { useAgentChanges } from "@/data/agentChanges";
import { recordRecent } from "@/data/commandPalette";
import { useCurrentProject } from "@/data/currentProject";
import { useCurrentView } from "@/data/currentView";
import { canDeleteImport, canWriteImport } from "@/data/permissions";
import { send } from "@/utils/send";

const canWrite = canWriteImport();
const canDelete = canDeleteImport();

const props = defineProps({
	name: { type: String, required: true },
	tab: { type: String, default: "overview" },
});

const route = useRoute();
const router = useRouter();

const imp = useDoc({ doctype: "Wikify Import", name: props.name });
const backLabel = computed(() => (imp.doc?.project ? "Back to project" : "Back to projects"));

const tabs = [
	{ label: "Overview", value: "overview" },
	{ label: "Pages", value: "wiki" },
];
const isTab = (value) => tabs.some((tab) => tab.value === value);
// The route picks the tab, so a tab with unsaved text can stop the switch. A link without a tab
// passes "" rather than undefined, so the prop default never applies. Replace keeps tab switches
// out of history. Each tab's query (spot, page) is its own.
const activeTab = computed({
	get: () => (isTab(props.tab) ? props.tab : "overview"),
	set: (tab) =>
		route.params.tab !== tab &&
		router.replace({ name: "ImportDetail", params: { name: props.name, tab } }),
});

const status = computed(() => imp.doc?.status);
const shownStatus = computed(() => displayStatus(imp.doc));
// On a phone the title needs the room of the badge, and the tab or the button tells the status.
const badgeClass = computed(() => {
	if (!["Processing", "Failed"].includes(status.value)) return "";
	if (activeTab.value === "wiki") return "max-sm:hidden";
	return canWrite ? "max-[389px]:hidden" : "";
});

// A job that died never reports back, and the scheduled check may be off, so the page asks
// once when it opens.
const stalledCheck = useCall({
	url: "/api/v2/method/wikify.api.imports.check_stalled",
	method: "POST",
	immediate: false,
});
let checkedStalled = false;
watch(
	() => status.value === "Processing",
	async (processing) => {
		if (!processing || checkedStalled || !canWrite) return;
		checkedStalled = true;
		await send(stalledCheck, { import_name: props.name });
		if (stalledCheck.data) imp.reload();
	},
	{ immediate: true }
);
async function confirmDelete() {
	if (wikiTab.value && !(await wikiTab.value.leaveEditor())) return;
	const project = imp.doc?.project;
	confirmDeleteDocument({
		title: imp.doc?.import_title || props.name,
		deleteCall: imp.delete,
		onDeleted: () =>
			router.replace(
				project
					? { name: "ProjectDetail", params: { name: project } }
					: { name: "Projects" }
			),
	});
}

useCurrentView(() => ({ project: imp.doc?.project, document: imp.doc?.source_document }));
useCurrentProject(
	() =>
		imp.doc?.project && {
			name: imp.doc.project,
			label: imp.doc.project_name || imp.doc.project,
		}
);

watch(
	() => imp.doc?.import_title,
	(label) =>
		label &&
		recordRecent({
			kind: "import",
			name: props.name,
			label,
			sub: imp.doc.project_name,
			project: imp.doc.project,
		})
);

const wikiTab = ref(null);
const reviewBusy = computed(() => isActive(status.value) || !imp.doc?.source_document);

const review = useCall({
	url: "/api/v2/method/wikify.api.review.get_review",
	params: () => ({ import_name: props.name }),
	immediate: false,
});
function reloadReview() {
	if (!reviewBusy.value) review.reload();
}
watch(reviewBusy, reloadReview, { immediate: true });

const spaceRoute = useCall({
	url: "/api/v2/method/wikify.api.wiki.get_space_route",
	method: "GET",
	params: () => ({ wiki_space: imp.doc?.wiki_space }),
	immediate: false,
});
watch(
	() => imp.doc?.wiki_space,
	(wikiSpace) => wikiSpace && spaceRoute.reload(),
	{ immediate: true }
);
const wikiUrl = computed(() => spaceRoute.data && `/${spaceRoute.data}`);

const publishSummary = useCall({
	url: "/api/v2/method/wikify.api.imports.get_publish_summary",
	params: () => ({ import_name: props.name }),
	immediate: false,
});
const showPublish = ref(false);
async function askToPublish() {
	if (wikiTab.value && !(await wikiTab.value.leaveEditor())) return;
	await publishSummary.reload();
	if (publishSummary.error) {
		toast.error(
			errorText(
				publishSummary.error,
				"Could not check the wiki for open spots. Nothing was published. Try again."
			)
		);
		return;
	}
	showPublish.value = true;
	reloadReview();
}
function onPublishSettled() {
	imp.reload();
	onReviewChanged();
}

const retryCall = useCall({
	url: "/api/v2/method/wikify.api.imports.retry",
	method: "POST",
	immediate: false,
});
const work = useRemainingWork(props.name, () => imp.doc);
async function retry() {
	await send(retryCall, { import_name: props.name });
	if (retryCall.error) {
		toast.error(errorText(retryCall.error, "Could not retry the import"));
		return;
	}
	imp.reload();
}

const cancelCall = useCall({
	url: "/api/v2/method/wikify.api.imports.cancel_import",
	method: "POST",
	immediate: false,
});
function confirmCancel() {
	dialog.danger({
		title: "Cancel this import?",
		message:
			"Finished pages are kept, and you can continue later. AI work already done is not refunded.",
		confirmLabel: "Cancel import",
		cancelLabel: "Keep importing",
		async onConfirm() {
			await send(cancelCall, { import_name: props.name });
			imp.reload();
			if (cancelCall.error) {
				throw new Error(errorText(cancelCall.error, "Could not cancel the import"));
			}
		},
	});
}

const showRaw = ref(false);
const menu = computed(() => [
	{ label: "Raw log", icon: "lucide-terminal", onClick: () => (showRaw.value = true) },
	...(canDelete && !isActive(status.value)
		? [{ label: "Delete document", icon: "lucide-trash-2", onClick: confirmDelete }]
		: []),
]);

// A page with an open spot opens that spot; any other page opens in the PDF pane.
function openPage(pageNo) {
	const spot = review.data?.issues.find(
		(issue) => issue.target.page_no === pageNo && !issue.target.page_end
	);
	router.push({
		name: "ImportDetail",
		params: { name: props.name, tab: "wiki" },
		query: spot ? { spot: spot.id } : { pdf: pageNo },
	});
}

function onReviewChanged() {
	review.reload();
	wikiTab.value?.reload();
}

// Realtime
const socket = useSocket();
useDocRooms(
	"Wikify Import",
	() => [props.name],
	() => isActive(status.value) && imp.reload()
);
function onProgress(payload) {
	if (payload.import !== props.name || !imp.doc) return;
	const statusChanged = payload.status && payload.status !== imp.doc.status;
	imp.doc.stage_progress = payload.percent;
	imp.doc.stage_label = payload.stage_label;
	imp.doc.stage_key = payload.stage_key;
	imp.doc.expected_end = payload.expected_end;
	if (payload.status) imp.doc.status = payload.status;
	// Terminal transitions carry fields set server-side (source_document, wiki_space, error).
	if (statusChanged && !isActive(payload.status)) {
		imp.reload();
		wikiTab.value?.reload();
		reloadReview();
	} else if (statusChanged || !imp.doc.started_at) {
		// The job stamps started_at as it starts, and the Overview tab shows it.
		imp.reload();
	}
}
useAgentChanges(() => {
	wikiTab.value?.reload();
	reloadReview();
});
function onVisionDone(payload) {
	if (payload.import !== props.name) return;
	if (payload.error) {
		toast.error(`The vision pass failed again. ${payload.error}`);
		return;
	}
	toast.success("Pages read again");
	reloadReview();
}
onMounted(() => {
	socket?.on("wikify_import_progress", onProgress);
	socket?.on("wikify_vision_done", onVisionDone);
});
onUnmounted(() => {
	socket?.off("wikify_import_progress", onProgress);
	socket?.off("wikify_vision_done", onVisionDone);
});
</script>

<template>
	<div class="flex h-full min-h-0 flex-col">
		<AppPageHeader>
			<div class="flex min-w-0 items-center gap-2 sm:gap-3">
				<Button
					variant="ghost"
					icon="lucide-arrow-left"
					:label="backLabel"
					:tooltip="backLabel"
					:route="
						imp.doc?.project
							? { name: 'ProjectDetail', params: { name: imp.doc.project } }
							: { name: 'Projects' }
					"
				/>
				<RouterLink
					v-if="imp.doc?.project"
					:to="{ name: 'ProjectDetail', params: { name: imp.doc.project } }"
					class="hidden shrink-0 text-base text-ink-gray-5 hover:text-ink-gray-7 lg:block"
					>{{ imp.doc.project_name || "Project" }}
					<span class="text-ink-gray-4" aria-hidden="true">/</span></RouterLink
				>
				<Skeleton v-if="!imp.doc && !imp.error" class="h-4 w-40 rounded-4" />
				<h1
					v-else
					class="truncate text-md text-ink-gray-9 max-sm:line-clamp-2 max-sm:whitespace-normal max-sm:leading-5 max-sm:[overflow-wrap:anywhere]"
				>
					{{ imp.doc?.import_title || "Document" }}
				</h1>
				<Badge
					v-if="status"
					:label="shownStatus"
					:theme="statusTheme(shownStatus)"
					variant="subtle"
					class="shrink-0"
					:class="badgeClass"
				/>
			</div>
			<template #actions>
				<div class="flex shrink-0 items-center gap-2 pl-2">
					<Button
						v-if="
							status === 'In Review' && canWrite && review.data?.read_only === false
						"
						:variant="wikiTab?.isEditing ? 'subtle' : 'solid'"
						label="Publish"
						:loading="publishSummary.loading"
						@click="askToPublish"
					/>
					<Button
						v-else-if="status === 'Failed' && canWrite"
						variant="solid"
						:label="isCancelled(imp.doc) ? 'Continue' : 'Retry'"
						:disabled="work.isStopping"
						:loading="retryCall.loading"
						@click="retry"
					/>
					<Button
						v-else-if="status === 'Processing' && canWrite"
						aria-label="Cancel import"
						@click="confirmCancel"
						>Cancel<span class="max-sm:hidden"> import</span></Button
					>
					<Button
						v-else-if="status === 'Published' && wikiUrl"
						variant="solid"
						label="Open wiki"
						icon-right="lucide-arrow-up-right"
						:href="wikiUrl"
					/>
					<Dropdown v-if="imp.doc" :options="menu" align="end">
						<Button
							variant="ghost"
							icon="lucide-more-horizontal"
							label="More actions"
						/>
					</Dropdown>
				</div>
			</template>
		</AppPageHeader>

		<div
			v-if="imp.error && !imp.doc"
			class="flex flex-col items-center px-4 py-20 text-center"
			role="alert"
		>
			<span class="lucide-cloud-off size-6 text-ink-gray-4" aria-hidden="true" />
			<h2 class="mt-3 text-base-semibold text-ink-gray-8">Could not load this document</h2>
			<Button
				class="mt-4 touch:h-10"
				label="Try again"
				icon-left="lucide-rotate-cw"
				:loading="imp.loading"
				@click="imp.reload()"
			/>
		</div>
		<Tabs
			v-else
			v-model="activeTab"
			size="md"
			class="min-h-0 flex-1 overflow-hidden [&>[data-slot=tab-list]]:px-5 [&>[data-state=active]]:flex [&>[data-state=active]]:min-h-0 [&>[data-state=active]]:flex-1 [&>[data-state=active]]:flex-col [&>[data-state=active]]:overflow-auto"
			:tabs="tabs"
		>
			<template #tab-panel="{ tab }">
				<ReviewWorkspace
					v-if="tab.value === 'wiki'"
					ref="wikiTab"
					:import-name="name"
					:imp="imp.doc"
					:review="review"
					:work="work"
					@changed="onReviewChanged"
					@show-raw="showRaw = true"
				/>
				<OverviewTab
					v-else
					:import-name="name"
					:status="status"
					:open-spots="review.data?.summary.open ?? null"
					@show-raw="showRaw = true"
					@retry="retry"
					@open-page="openPage"
				/>
			</template>
		</Tabs>
		<PublishDialog
			v-if="publishSummary.data"
			v-model:open="showPublish"
			:import-name="name"
			:summary="publishSummary.data"
			@settled="onPublishSettled"
		/>
		<RawLogDialog
			v-model:open="showRaw"
			:import-name="name"
			:error="imp.doc?.traceback || imp.doc?.error"
		/>
	</div>
</template>
