// SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
// SPDX-License-Identifier: MIT
import { expect, layoutProblems, open, test } from "./fixtures";

/** A wide photo, larger than the app keeps it. */
async function photo(page: import("@playwright/test").Page): Promise<Buffer> {
  const encoded = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 2400;
    canvas.height = 1200;
    const context = canvas.getContext("2d")!;
    context.fillStyle = "#3a7";
    context.fillRect(0, 0, 2400, 1200);
    return canvas.toDataURL("image/png").split(",")[1];
  });
  return Buffer.from(encoded, "base64");
}

test("a picture of the house is made smaller, saved and shown on the overview (#793)", async ({ page, api }) => {
  await open(page, "more/appearance");
  const buffer = await photo(page);
  await expect(page.getByRole("img", { name: "Dein Haus" })).toHaveCount(0);
  const sent = page.waitForRequest((r) => r.method() === "PUT" && r.url().endsWith("/api/house-picture"));
  await page.getByLabel("Bild auswählen").first().setInputFiles({ name: "haus.png", mimeType: "image/png", buffer });
  const picture = `data:image/jpeg;base64,${(await sent).postDataJSON().picture}`;
  const size = await page.evaluate(async (src) => {
    const image = new Image();
    image.src = src;
    await image.decode();
    return [image.naturalWidth, image.naturalHeight];
  }, picture);
  expect(size).toEqual([1280, 640]);

  api.override("/api/house-picture", { picture });
  await open(page, "");
  await expect(page.getByRole("img", { name: "Dein Haus" })).toBeVisible();
  expect(await layoutProblems(page)).toEqual([]);
  await open(page, "more/appearance");
  await expect(page.getByRole("button", { name: "Bild entfernen" })).toBeVisible();
});

test("a file that is no picture says so (#793)", async ({ page }) => {
  await open(page, "more/appearance");
  await page.getByLabel("Bild auswählen").first().setInputFiles({ name: "a.jpg", mimeType: "image/jpeg", buffer: Buffer.from("text") });
  await expect(page.getByText("Dieses Bild lässt sich nicht öffnen.")).toBeVisible();
});
