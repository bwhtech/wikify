<script setup>
import { computed, ref, watch } from "vue";
import {
	Badge,
	Button,
	ErrorMessage,
	FormControl,
	SettingsBody,
	SettingsContent,
	SettingsDialog,
	SettingsHeader,
	SettingsNavGroup,
	SettingsNavItem,
	SettingsPanel,
	SettingsSidebar,
	Switch,
	toast,
	useCall,
	useDoc,
} from "frappe-ui";
import CategoriesSettings from "@/components/categories/CategoriesSettings.vue";
import SettingRow from "@/components/settings/SettingRow.vue";
import { useIsMobile } from "@/composables/useMediaQuery";
import { canManageFilters, canManageModelKey } from "@/data/permissions";
import { settings as settingsDialog } from "@/data/settingsRoute";
import { visibleSettingsTabs } from "@/data/settingsTabs";

// Wikify Settings is a Single, so its name equals the doctype. Admins and managers only (enforced
// by the doctype's permissions), so this dialog leans on the standard document API.
const SINGLE = "Wikify Settings";
const settings = useDoc({ doctype: SINGLE, name: SINGLE });

// Save via the standard v2 document-update endpoint (a full doc.save() on the server, so
// the Password field encrypts correctly). useDoc's own setValue is wired to the same
// route but doesn't fire in this frappe-ui build, so we drive it explicitly.
const save = useCall({
	url: `/api/v2/document/${SINGLE}/${SINGLE}`,
	method: "PUT",
	immediate: false,
});

// The OpenRouter key is a Password field: the standard API returns it masked ("*****"),
// never the real secret. So the input stays blank and only a typed key is written.
const keyIsSet = computed(() => !!settings.doc?.openrouter_api_key);
const newKey = ref("");
const replacingKey = ref(false);
const showKeyInput = computed(() => !keyIsSet.value || replacingKey.value);

const isMobile = useIsMobile();
const isDeveloperMode = !!window.developer_mode;

// The dialog's focus trap lands on the active nav tab, which paints a focus ring before the
// user has done anything. Start on the panel instead; Tab still reaches the nav.
watch(
	() => settingsDialog.open,
	(open) => {
		if (!open) return;
		setTimeout(() =>
			document
				.querySelector('[role="dialog"] [role="tabpanel"][data-state="active"]')
				?.focus({ preventScroll: true })
		);
	},
	{ immediate: true }
);
const showFiltersTab = canManageFilters();

const MODEL_FIELDS = [
	{
		key: "vlm_model",
		label: "Vision",
		info: "Reads a page again from its image when the first reading is weak.",
	},
	{
		key: "cleanup_model",
		label: "Cleanup",
		info: "Tidies each page's markdown. A cheap text model is enough.",
	},
	{
		key: "judge_model",
		label: "Judge",
		info: "Grades each reading. Use a different model from Vision, so it does not grade its own work.",
	},
	{ key: "outline_model", label: "Outline", info: "Decides which sections become wiki pages." },
];

const SCORING_SECTIONS = [
	{
		label: "Judging",
		fields: [
			{
				key: "pass_threshold",
				label: "Pass score",
				info: "A page that scores this or more counts as a good read.",
				step: "0.01",
			},
			{
				key: "escalate_threshold",
				label: "Re-read score",
				info: "A page between this and the pass score is read again. Below it, a person should review the page.",
				step: "0.01",
			},
		],
	},
	{
		label: "Reading pages",
		fields: [
			{
				key: "cleanup_recall_tolerance",
				label: "Cleanup tolerance",
				info: "How much text the cleanup may drop before Wikify keeps the first reading.",
				step: "0.01",
			},
			{
				key: "render_dpi",
				label: "Image DPI",
				info: "Resolution of the page images sent to the vision model.",
			},
			{
				key: "visual_min_chars",
				label: "Visual page text limit",
				info: "A page with fewer characters than this, plus a figure or table, counts as a visual page.",
			},
			{
				key: "visual_min_drawings",
				label: "Mixed page drawing limit",
				info: "A page with at least this many drawn shapes counts as text with figures.",
			},
		],
	},
	{
		label: "Limits",
		fields: [
			{ key: "remediation_workers", label: "Remediation workers" },
			{
				key: "max_pdf_pages",
				label: "Pages per PDF",
				info: "A longer PDF is refused when an import starts. 0 means the default of 1000.",
			},
		],
	},
];
const NUMBER_FIELDS = SCORING_SECTIONS.flatMap((section) => section.fields);

// Local editable copy, seeded once the doc arrives (and re-seeded after a save reload).
const form = ref({});
const saved = ref("");

watch(
	() => settings.doc,
	(doc) => {
		if (!doc) return;
		const next = {};
		for (const f of [...MODEL_FIELDS, ...NUMBER_FIELDS]) next[f.key] = doc[f.key] ?? "";
		next.judge_all_pages = !!doc.judge_all_pages;
		next.use_local_models = !!doc.use_local_models;
		if (canManageModelKey()) {
			next.daily_spend_limit = doc.daily_spend_limit || "";
			next.stop_paid_ai = !!doc.stop_paid_ai;
		}
		form.value = next;
		saved.value = snapshot(next);
		newKey.value = "";
		replacingKey.value = false;
	},
	{ immediate: true }
);

// Inputs hand back strings, so compare values as text: 0.9 and "0.9" are the same.
function snapshot(values) {
	return JSON.stringify(
		Object.entries(values).map(([key, value]) => [
			key,
			typeof value === "boolean" ? value : String(value ?? ""),
		])
	);
}
const dirty = computed(() => snapshot(form.value) !== saved.value || !!newKey.value.trim());

function cancelReplace() {
	newKey.value = "";
	replacingKey.value = false;
}

async function submit() {
	// The key is omitted unless the user typed one, so a save never clobbers the secret.
	const fields = {
		...form.value,
		judge_all_pages: form.value.judge_all_pages ? 1 : 0,
		use_local_models: form.value.use_local_models ? 1 : 0,
	};
	if (canManageModelKey()) fields.stop_paid_ai = form.value.stop_paid_ai ? 1 : 0;
	if (newKey.value.trim()) fields.openrouter_api_key = newKey.value.trim();
	// submit() resolves (it doesn't throw) on a server error — it sets save.error.
	await save.submit(fields);
	if (save.error) return;
	await settings.reload();
	toast.success("Settings saved");
}

const PANELS = [
	{ value: "openrouter", title: "OpenRouter" },
	{ value: "models", title: "Models" },
	{ value: "scoring", title: "Scoring" },
].filter((panel) => panel.value !== "openrouter" || canManageModelKey());
</script>

<template>
	<!-- One form spans all panels, so keep hidden panels mounted to preserve edits. -->
	<SettingsDialog
		v-model="settingsDialog.open"
		v-model:tab="settingsDialog.tab"
		:unmount-on-hide="false"
	>
		<SettingsSidebar class="max-sm:max-h-none">
			<div v-if="isMobile" class="flex items-center gap-1">
				<div class="-my-1 flex min-w-0 flex-1 gap-1 overflow-x-auto p-1">
					<SettingsNavItem
						v-for="tab in visibleSettingsTabs()"
						:key="tab.value"
						:value="tab.value"
						class="shrink-0 max-sm:w-auto"
					>
						{{ tab.label }}
					</SettingsNavItem>
				</div>
				<Button
					size="md"
					variant="ghost"
					icon="lucide-x"
					label="Close settings"
					@click="settingsDialog.open = false"
				/>
			</div>
			<SettingsNavGroup v-else label="Wikify">
				<SettingsNavItem
					v-for="tab in visibleSettingsTabs()"
					:key="tab.value"
					:value="tab.value"
				>
					<template #prefix>
						<span
							:class="[tab.icon, 'size-4 shrink-0 text-ink-gray-6']"
							aria-hidden="true"
						/>
					</template>
					{{ tab.label }}
				</SettingsNavItem>
			</SettingsNavGroup>
		</SettingsSidebar>

		<SettingsContent>
			<SettingsPanel
				v-for="panel in PANELS"
				:key="panel.value"
				:value="panel.value"
				class="min-w-0"
			>
				<SettingsHeader :title="panel.title">
					<template #actions>
						<!-- Fixed height, so the rows do not move when Save appears. -->
						<div class="flex h-8 items-center gap-2">
							<template v-if="dirty">
								<Badge label="Unsaved" theme="orange" variant="subtle" />
								<Button
									variant="solid"
									label="Save"
									:loading="save.loading"
									@click="submit"
								/>
							</template>
						</div>
					</template>
				</SettingsHeader>
				<SettingsBody>
					<ErrorMessage class="mb-4" :message="save.error?.message" />

					<div
						v-if="panel.value === 'openrouter'"
						class="divide-y divide-outline-gray-1"
					>
						<SettingRow
							title="API key"
							label-for="settings-openrouter-key"
							info="Your OpenRouter key for all AI steps. Stored encrypted."
						>
							<template v-if="!showKeyInput">
								<Badge label="Saved" theme="green" variant="subtle" />
								<Button label="Replace" @click="replacingKey = true" />
							</template>
							<template v-else>
								<FormControl
									id="settings-openrouter-key"
									v-model="newKey"
									class="w-64"
									type="password"
									placeholder="sk-or-v1-…"
									autocomplete="off"
								/>
								<Button v-if="keyIsSet" label="Cancel" @click="cancelReplace" />
							</template>
						</SettingRow>
						<SettingRow
							title="Daily spending limit (USD)"
							label-for="settings-daily-spend-limit"
							info="For the whole site. AI work stops for the day when Wikify has spent this much. Empty means the default of 50. The assistant's own chat is not counted."
						>
							<FormControl
								id="settings-daily-spend-limit"
								v-model="form.daily_spend_limit"
								class="w-24"
								type="number"
								min="0"
								step="any"
								placeholder="50"
							/>
						</SettingRow>
						<SettingRow
							title="Stop AI work"
							label-for="settings-stop-paid-ai"
							info="Refuses new imports and re-reads. A running import stops after the pages it is reading, and Retry continues it later."
						>
							<Switch id="settings-stop-paid-ai" v-model="form.stop_paid_ai" />
						</SettingRow>
					</div>

					<div v-else-if="panel.value === 'models'">
						<div v-if="isDeveloperMode" class="mb-6 divide-y divide-outline-gray-1">
							<SettingRow
								title="Local models"
								label-for="settings-use-local-models"
								info="Runs every AI step on Sonnet through this machine's Claude Code login. The models below are ignored while this is on. Developer mode only."
							>
								<Switch
									id="settings-use-local-models"
									v-model="form.use_local_models"
								/>
							</SettingRow>
						</div>
						<h3 class="text-base-semibold text-ink-gray-8">OpenRouter models</h3>
						<div
							class="mt-1 divide-y divide-outline-gray-1"
							:class="form.use_local_models && 'opacity-50'"
						>
							<SettingRow
								v-for="f in MODEL_FIELDS"
								:key="f.key"
								:title="f.label"
								:info="f.info"
								:label-for="`settings-${f.key}`"
							>
								<FormControl
									:id="`settings-${f.key}`"
									v-model="form[f.key]"
									class="w-72"
									type="text"
									placeholder="provider/model"
									:disabled="form.use_local_models"
								/>
							</SettingRow>
						</div>
					</div>

					<div v-else class="space-y-8">
						<div class="divide-y divide-outline-gray-1">
							<SettingRow
								title="Judge all pages"
								label-for="settings-judge-all-pages"
								info="Also grades text pages. Visual pages are always graded. Costs more."
							>
								<Switch
									id="settings-judge-all-pages"
									v-model="form.judge_all_pages"
								/>
							</SettingRow>
						</div>
						<section v-for="section in SCORING_SECTIONS" :key="section.label">
							<h3 class="text-base-semibold text-ink-gray-8">{{ section.label }}</h3>
							<div class="mt-1 divide-y divide-outline-gray-1">
								<SettingRow
									v-for="f in section.fields"
									:key="f.key"
									:title="f.label"
									:info="f.info"
									:label-for="`settings-${f.key}`"
								>
									<FormControl
										:id="`settings-${f.key}`"
										v-model="form[f.key]"
										class="w-24"
										type="number"
										:step="f.step || '1'"
									/>
								</SettingRow>
							</div>
						</section>
					</div>
				</SettingsBody>
			</SettingsPanel>
			<SettingsPanel v-if="showFiltersTab" value="categories" class="min-w-0">
				<CategoriesSettings />
			</SettingsPanel>
		</SettingsContent>
	</SettingsDialog>
</template>

<!--
	frappe-ui's SettingsDialog pins its panel to `sm:min-h-[560px]`, which beats the
	`h-[min(860px,calc(100vh-8rem))]` on the same element once the viewport is shorter than
	688px (560 + the 8rem of margin). The panel then runs past the bottom of the screen and
	clips its own header — the Save button and the panel title go with it — with nothing
	scrolling to bring them back. Measured at a 577px viewport: 560px tall from y=48, so
	31px overflows.

	The floor is unreachable from the outside: it sits on a TabsRoot inside the component,
	there is no prop for it, and the dialog teleports to <body> so a scoped rule cannot
	reach it either. Hence a plain rule, narrowed to the settings panel and to the viewports
	that cannot afford the floor. Delete it once frappe-ui makes that min-height
	viewport-aware; the `h-` on the same element already computes the right size.
-->
<style>
/* On phones the settings dialog becomes a full-screen sheet: frappe-ui's overlay padding and
   card margins would leave the app's bottom bar peeking under it, and its 4.4rem side padding
   leaves about 200px for the content. */
@media (max-width: 639px) {
	div:has(> [role="dialog"] > [data-orientation="vertical"]) {
		padding: 0;
	}
	[role="dialog"]:has(> [data-orientation="vertical"]) {
		margin: 0;
		border-radius: 0;
	}
	[role="dialog"] > [data-orientation="vertical"] {
		width: 100%;
		height: 100dvh;
		padding-top: env(safe-area-inset-top, 0px);
		padding-bottom: env(safe-area-inset-bottom, 0px);
	}
	[role="dialog"] > [data-orientation="vertical"] .px-\[4\.4rem\] {
		padding-inline: 1rem;
	}
	[role="dialog"] > [data-orientation="vertical"] .pt-10 {
		padding-top: 1.25rem;
	}
}
@media (min-width: 640px) and (max-height: 688px) {
	[role="dialog"] [data-orientation="vertical"] {
		min-height: 0;
	}
}
</style>
