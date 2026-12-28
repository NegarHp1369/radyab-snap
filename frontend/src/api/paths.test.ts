import { expect, it } from "vitest";
import contract from "../../../docs/contracts.md?raw";
import { apiPaths } from "./paths";

it("builds the URLs listed in the team's API contract", () => {
  const keys = new Set<string>();
  const entries = contract.matchAll(/^\| `[A-Z]+ (\/[^`]+)` \| `(\w+)` \|/gm);
  for (const [, path, key] of entries) {
    keys.add(key);
    const build = apiPaths[key as keyof typeof apiPaths];
    const url = typeof build === "function" ? build(7, 9) : build;
    expect(url, key).toBe(
      "/api/v1" + path.replace("{id}", "7").replace("{message_id}", "9"),
    );
  }
  expect(keys).toEqual(new Set(Object.keys(apiPaths)));
});
