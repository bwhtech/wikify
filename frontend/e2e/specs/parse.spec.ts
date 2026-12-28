import { expect, test } from "../helpers/test";

test.describe("parse", () => {
	test(
		"F-PARSE-06 parse a 398-page PDF to In Review",
		{
			tag: ["@functional", "@parse"],
			annotation: { type: "issue", description: "https://github.com/bwhtech/wikify/issues/22" },
		},
		async () => {
			test.fixme(
				true,
				"no public 400-page PDF in the suite; #22 (the 1 h job timeout) is fixed, so this needs only a large CC-licensed fixture",
			);
		},
	);

	test(
		"F-PARSE-08 Retry is refused for an import that did not fail",
		{ tag: ["@negative", "@parse"] },
		async ({ page, api, fixture }) => {
			await expect(
				api.call("wikify.api.imports.retry", { import_name: fixture.review.import }),
			).rejects.toThrow(/Only a failed import can be retried/);
			await page.goto(`/wikify/import/${fixture.review.import}`);
			await expect(page.getByRole("button", { name: "Publish", exact: true })).toBeVisible();
			await expect(page.getByRole("button", { name: "Retry", exact: true })).toHaveCount(0);
		},
	);
});
