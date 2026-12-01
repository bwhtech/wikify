<script setup>
import { computed, ref, watch, onMounted, onUnmounted } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
	Badge,
	Button,
	Dropdown,
	Progress,
	TabButtons,
	Tabs,
	dayjs,
	dialog,
	toast,
	useCall,
	useDoc,
	useList,
} from "frappe-ui";
import AppPageHeader from "@/components/AppPageHeader.vue";
import { useSocket } from "@/socket";
import { statusTheme, isActive } from "@/utils/status";
import { confirmDeleteDocument } from "@/utils/deleteDocument";
import { plural } from "@/utils/format";
import PageReview from "@/components/PageReview.vue";
import SectionTree from "@/components/SectionTree.vue";
import ReviewTab from "@/components/review/ReviewTab.vue";
import { setDocument, setProject } from "@/data/agentContext";
import { recordRecent } from "@/data/commandPalette";

const props = defineProps({
	name: { type: String, required: true },
	tab: { type: String, default: "pdf" },
});

const route = useRoute();
const router = useRouter();

const imp = useDoc({ doctype: "Wikify Import", name: props.name });

// Keys are route params, so they don't always match the labels.
const tabs = [
	{ label: "Review", key: "review" },
	{ label: "PDF", key: "pdf" },
	{ label: "Pages", key: "pages" },
	{ label: "Wiki", key: "tree" },
	{ label: "Logs", key: "overview" },
];
const tabKeys = tabs.map((t) => t.key);
// A link without a tab passes "" rather than undefined, so the prop default never applies.
const activeTab = ref(Math.max(0, tabKeys.indexOf(props.tab || "pdf")));

// Persist the active tab in the route (path param) so a refresh restores it. Use
// replace so tab-switching doesn't flood browser history; preserve any query (the
// Pages filter/page sub-state lives there).
watch(activeTab, (i) => {
	const key = tabKeys[i] ?? "pdf";
	if (route.params.tab !== key) {
		router.replace({
			name: "ImportDetail",
			params: { name: props.name, tab: key },
			query: route.query,
		});
	}
});
// Reflect external route changes (back/forward, deep link) back into the tab.
watch(
	() => props.tab,
	(key) => {
		const i = tabKeys.indexOf(key);
		if (i >= 0 && i !== activeTab.value) activeTab.value = i;
	}
);

// Streaming log
const logs = useList({
	doctype: "Import Log Entry",
	fields: ["name", "idx_seq", "level", "stage", "message", "creation"],
	filters: { import: props.name },
	orderBy: "creation desc",
	limit: 500,
});
const logOrder = ref("desc");
const sortedLogs = computed(() =>
	[...(logs.data || [])].sort((a, b) =>
		logOrder.value === "desc" ? b.idx_seq - a.idx_seq : a.idx_seq - b.idx_seq
	)
);

const status = computed(() => imp.doc?.status);
function confirmDelete() {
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

// Attach the document (with its project) as the agent's default context. Keyed on the
// source_document id so reloads (progress ticks) don't reset a page/section selection.
watch(
	() => imp.doc?.source_document,
	(sd) => {
		const projectChip = imp.doc?.project
			? { name: imp.doc.project, label: imp.doc.project_name || imp.doc.project }
			: null;
		if (sd) setDocument({ name: sd, label: imp.doc?.import_title || props.name }, projectChip);
		else if (projectChip) setProject(projectChip);
	},
	{ immediate: true }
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

const pageReview = ref(null);
const sectionTree = ref(null);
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

// An import opened without a tab lands on Review while it has open spots.
watch(
	() => review.data?.summary.open,
	(open) => {
		if (open && !route.params.tab) activeTab.value = tabKeys.indexOf("review");
	}
);

const space = useList({
	doctype: "Wiki Space",
	fields: ["name", "route"],
	filters: computed(() => ({ name: imp.doc?.wiki_space || "__none__" })),
	limit: 1,
	auto: true,
});
const wikiUrl = computed(() => space.data?.[0] && `/${space.data[0].route}`);

const publishCall = useCall({
	url: "/api/v2/method/wikify.api.imports.publish",
	method: "POST",
	immediate: false,
});
async function confirmPublish() {
	await review.reload();
	const blocking = review.data?.summary.blocks || 0;
	const spots = plural(blocking, "spot");
	dialog.confirm({
		title: blocking ? `Publish with ${spots} still blocking?` : "Publish the wiki?",
		message: blocking
			? `${spots} would render broken or lose content on the wiki. Readers will see them as they are.`
			: "Readers will see this wiki. After publishing, edits happen in the Wiki app.",
		confirmLabel: blocking ? "Publish anyway" : "Publish",
		theme: blocking ? "red" : undefined,
		async onConfirm() {
			await publishCall.submit({ import_name: props.name });
			if (publishCall.error) {
				throw new Error(publishCall.error?.messages?.[0] || "Could not publish the wiki");
			}
			toast.success("Wiki published");
			imp.reload();
			review.reload();
		},
	});
}

// Document-level audit score + LLM spend (0.4 slice 23) live on Source Document.
const sdStats = useList({
	doctype: "Source Document",
	fields: ["name", "mean_score", "canonical_mean", "llm_cost"],
	filters: computed(() => ({ name: imp.doc?.source_document || "__none__" })),
	limit: 1,
	auto: true,
});
const sourceStats = computed(() => sdStats.data?.[0] || null);
const docAudit = computed(
	() => sourceStats.value?.canonical_mean ?? sourceStats.value?.mean_score
);
function fmtCost(v) {
	return v ? `$${Number(v).toFixed(4)}` : "—";
}

// Realtime
const socket = useSocket();
function onProgress(payload) {
	if (payload.import !== props.name || !imp.doc) return;
	const statusChanged = payload.status && payload.status !== imp.doc.status;
	imp.doc.stage_progress = payload.percent;
	imp.doc.stage_label = payload.stage_label;
	if (payload.status) imp.doc.status = payload.status;
	// Terminal transitions carry fields set server-side (source_document, wiki_space, error).
	if (statusChanged && !isActive(payload.status)) {
		imp.reload();
		pageReview.value?.reload();
		sectionTree.value?.reload();
		reloadReview();
		sdStats.reload();
	} else if (statusChanged) {
		imp.reload();
	}
}
function onLog(payload) {
	if (payload.import !== props.name) return;
	if (Array.isArray(logs.data)) {
		logs.data.push({
			name: `live-${payload.idx_seq}`,
			idx_seq: payload.idx_seq,
			level: payload.level,
			stage: payload.stage,
			message: payload.message,
			creation: payload.creation,
		});
	}
}
// The AI agent's write tools change this document's data from the chat panel. Since
// 0.4 slice 25 the loop emits ONE aggregated event per turn (at answer-completion /
// confirm pauses) instead of one per tool — refetch everything the batch touched.
function onAgentMutation(payload) {
	const docs =
		payload.source_documents || (payload.source_document ? [payload.source_document] : []);
	if (!imp.doc || !docs.includes(imp.doc.source_document)) return;
	pageReview.value?.reload();
	sectionTree.value?.reload();
	reloadReview();
	sdStats.reload();
}
function onClassifyDone(payload) {
	if (payload.import !== props.name) return;
	if (payload.error) {
		toast.error("Reclassification failed");
		return;
	}
	toast.success("Sections reclassified");
	sectionTree.value?.reload();
	reloadReview();
	sdStats.reload();
}
onMounted(() => {
	socket?.on("wikify_import_progress", onProgress);
	socket?.on("wikify_import_log", onLog);
	socket?.on("wikify_agent_mutation", onAgentMutation);
	socket?.on("wikify_classify_done", onClassifyDone);
});
onUnmounted(() => {
	socket?.off("wikify_import_progress", onProgress);
	socket?.off("wikify_import_log", onLog);
	socket?.off("wikify_agent_mutation", onAgentMutation);
	socket?.off("wikify_classify_done", onClassifyDone);
});

const levelColor = { info: "text-ink-gray-7", warn: "text-ink-amber-6", error: "text-ink-red-6" };
</script>

<template>
	<div>
		<AppPageHeader>
			<div class="flex min-w-0 items-center gap-2 sm:gap-3">
				<Button
					variant="ghost"
					icon="lucide-arrow-left"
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
				<h1 class="truncate text-md text-ink-gray-9">
					{{ imp.doc?.import_title || name }}
				</h1>
				<Badge
					v-if="status"
					:label="status"
					:theme="statusTheme(status)"
					variant="subtle"
					class="shrink-0"
				/>
				<Progress
					v-if="isActive(status)"
					:value="imp.doc?.stage_progress || 0"
					size="sm"
					class="w-16 shrink-0 sm:w-40"
				/>
				<span
					v-if="isActive(status)"
					class="hidden truncate text-sm text-ink-gray-5 lg:block"
					>{{ imp.doc?.stage_label }}</span
				>
			</div>
			<template #actions>
				<div class="flex shrink-0 items-center gap-2 pl-2">
					<Button
						v-if="status === 'In Review'"
						variant="solid"
						label="Publish"
						:loading="publishCall.loading"
						@click="confirmPublish"
					/>
					<Button
						v-else-if="status === 'Published' && wikiUrl"
						variant="solid"
						label="Open wiki"
						icon-right="lucide-arrow-up-right"
						:link="wikiUrl"
					/>
					<Dropdown
						v-if="imp.doc && !isActive(status)"
						:options="[
							{
								label: 'Delete document',
								icon: 'lucide-trash-2',
								onClick: confirmDelete,
							},
						]"
						placement="right"
					>
						<Button
							variant="ghost"
							icon="lucide-more-horizontal"
							label="More actions"
						/>
					</Dropdown>
				</div>
			</template>
		</AppPageHeader>

		<Tabs v-model="activeTab" :tabs="tabs">
			<template #tab-panel="{ tab }">
				<ReviewTab
					v-if="tab.key === 'review'"
					:import-name="name"
					:busy="reviewBusy"
					:review="review"
				/>

				<!-- Overview -->
				<div v-else-if="tab.key === 'overview'" class="body-container pt-5 pb-40">
					<div class="grid grid-cols-2 gap-4 sm:grid-cols-4">
						<div>
							<p class="text-sm text-ink-gray-5">Pages</p>
							<p class="text-base text-ink-gray-8">
								{{ imp.doc?.page_count ?? "—" }}
							</p>
						</div>
						<div>
							<p class="text-sm text-ink-gray-5">Status</p>
							<p class="text-base text-ink-gray-8">{{ status }}</p>
						</div>
						<div>
							<p class="text-sm text-ink-gray-5">Started</p>
							<p class="text-base text-ink-gray-8">
								{{ imp.doc?.started_at || "—" }}
							</p>
						</div>
						<div>
							<p class="text-sm text-ink-gray-5">Completed</p>
							<p class="text-base text-ink-gray-8">
								{{ imp.doc?.completed_at || "—" }}
							</p>
						</div>
						<div>
							<p class="text-sm text-ink-gray-5">Audit score</p>
							<p class="text-base text-ink-gray-8">
								{{ docAudit != null ? Number(docAudit).toFixed(2) : "—" }}
							</p>
						</div>
						<div>
							<p class="text-sm text-ink-gray-5">LLM cost</p>
							<p class="text-base tabular-nums text-ink-gray-8">
								{{ fmtCost(sourceStats?.llm_cost) }}
							</p>
						</div>
					</div>

					<div
						v-if="imp.doc?.error"
						class="mt-5 rounded border border-outline-red-3 bg-surface-red-2 p-3"
					>
						<p class="mb-1 text-sm font-medium text-ink-red-6">Error</p>
						<pre class="overflow-x-auto whitespace-pre-wrap text-xs text-ink-red-6">{{
							imp.doc.error
						}}</pre>
					</div>

					<div class="mt-6">
						<div class="mb-2 flex items-center justify-between gap-2">
							<p class="text-sm text-ink-gray-5">Log</p>
							<TabButtons
								v-model="logOrder"
								:options="[
									{ label: 'Newest first', value: 'desc' },
									{ label: 'Oldest first', value: 'asc' },
								]"
							/>
						</div>
						<div
							class="rounded-md border border-outline-gray-1 bg-surface-gray-1 p-3 font-mono text-xs"
						>
							<p v-if="!logs.data?.length" class="text-ink-gray-5">
								No log entries yet.
							</p>
							<div
								v-for="entry in sortedLogs"
								:key="entry.name"
								class="flex gap-2 py-0.5"
								:class="levelColor[entry.level] || 'text-ink-gray-7'"
							>
								<span class="shrink-0 tabular-nums text-ink-gray-4">{{
									dayjs(entry.creation).format("D MMM, HH:mm:ss")
								}}</span>
								<span class="shrink-0 text-ink-gray-4">[{{ entry.stage }}]</span>
								<span class="min-w-0 break-words">{{ entry.message }}</span>
							</div>
						</div>
					</div>
				</div>

				<!-- Pages -->
				<div
					v-else-if="tab.key === 'pages'"
					class="h-[calc(100dvh-9.5rem)] sm:h-[calc(100vh-7rem)]"
				>
					<PageReview ref="pageReview" :source-document="imp.doc?.source_document" />
				</div>

				<!-- Wiki (tree editing + publish) -->
				<div
					v-else-if="tab.key === 'tree'"
					class="h-[calc(100dvh-9.5rem)] sm:h-[calc(100vh-7rem)]"
				>
					<SectionTree
						ref="sectionTree"
						:source-document="imp.doc?.source_document"
						:doc-title="imp.doc?.import_title || name"
						:status="status"
						:wiki-space="imp.doc?.wiki_space"
						:initial-section="route.query.section"
					/>
				</div>

				<!-- PDF (whole document) -->
				<div
					v-else-if="tab.key === 'pdf'"
					class="flex h-[calc(100dvh-9.5rem)] flex-col sm:h-[calc(100vh-7rem)]"
				>
					<!-- Mobile browsers routinely render an embedded PDF as a blank box, so the
					     way out is offered up front rather than only in the <object> fallback. -->
					<div
						v-if="imp.doc?.pdf"
						class="flex shrink-0 items-center justify-end border-b border-outline-gray-1 px-3 py-1.5 sm:hidden"
					>
						<a
							:href="imp.doc.pdf"
							target="_blank"
							class="text-sm text-ink-blue-6 hover:underline"
							>Open PDF in a new tab ↗</a
						>
					</div>
					<object
						v-if="imp.doc?.pdf"
						:data="`${imp.doc.pdf}#view=FitH`"
						type="application/pdf"
						class="min-h-0 w-full flex-1"
					>
						<p class="p-4 text-sm text-ink-gray-5">
							Can't embed the PDF here —
							<a :href="imp.doc.pdf" target="_blank" class="underline"
								>open it in a new tab</a
							>.
						</p>
					</object>
					<p v-else class="p-4 text-sm text-ink-gray-5">No PDF attached.</p>
				</div>
			</template>
		</Tabs>
	</div>
</template>
