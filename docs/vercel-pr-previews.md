# Recorded pull request previews

The GitHub acceptance run builds the recording-only application and visits it in a real browser. For same-repository pull requests it uploads the tested `dist` as `terrain-pr-static`. After acceptance succeeds, the publisher on the default branch posts a **TerrainTwin / recorded preview** status to the pull request's head commit. Its Details link opens the deployment. The publisher becomes active once its workflow exists on the default branch and the project variable below is set. [Acceptance](../.github/workflows/verify.yml) · [Publisher](../.github/workflows/preview.yml)

## Provision once

Use an existing Vercel team with CLI OIDC policy access. A team Owner configures the policy. The project for this workflow must be named `terraintwin-pr-previews`. Keep its environment variables empty and give it a separate origin from the live console. Every build can run arbitrary client-side JavaScript when someone opens it. Configure Deployment Protection for the intended review audience. The Vercel-generated hostname of this sandbox can exist independently of any live custom domain.

From an authenticated checkout run the following, replacing the project and team IDs with the Vercel-assigned identifiers. The first command is needed only if the preview project has yet to be created.

```bash
npx --yes vercel@68.9.0 project add terraintwin-pr-previews --scope "$PREVIEW_TEAM_ID"

npx --yes vercel@68.9.0 oidc-policies create \
  --name terraintwin-recorded-previews \
  --scope "$PREVIEW_TEAM_ID" --project "$PREVIEW_PROJECT_ID" \
  --issuer https://token.actions.githubusercontent.com \
  --claim aud=https://github.com/Ensive/terraintwin-ops-console/recorded-previews \
  --claim repository=Ensive/terraintwin-ops-console \
  --claim 'workflow_ref=Ensive/terraintwin-ops-console/.github/workflows/preview.yml@refs/heads/main' \
  --claim ref=refs/heads/main --claim event_name=workflow_run \
  --command deploy

npx --yes vercel@68.9.0 oidc-policies inspect "$PREVIEW_POLICY_ID" --scope "$PREVIEW_TEAM_ID"
gh variable set TERRAIN_PREVIEW_ORG_ID --body "$PREVIEW_TEAM_ID"
gh variable set TERRAIN_PREVIEW_POLICY_ID --body "$PREVIEW_POLICY_ID"
gh variable set TERRAIN_PREVIEW_PROJECT_ID --body "$PREVIEW_PROJECT_ID"
```

Inspect the returned policy before setting the variables. Its project scope must contain only the dedicated preview project. The Vercel CLI grants the API permissions behind the selected command. A `deploy` grant can cover actions beyond the particular flags in the shell command. The isolated project is the hosting boundary. The audience, workflow, event and default-branch claims determine which GitHub workload may request its short-lived credentials. The reviewer's browser and the pull request build job receive no OIDC deploy credentials. [Vercel CLI OIDC](https://vercel.com/docs/cli/oidc) · [Policy command](https://vercel.com/docs/cli/oidc-policies)

## Verify and operate

Open or update a same-repository pull request. After acceptance, check the head commit for the preview status. Verify that Details opens the recorded inspection, refresh a mission URL, and seek in the recording. A member can grant reviewer access through the preview project's Deployment Protection settings. If authentication fails, compare the policy's audience and workload claims with the publisher workflow. [Deployment Protection](https://vercel.com/docs/deployment-protection) · [OIDC conditions](https://vercel.com/docs/oidc/policies)

The publisher has no checkout step. It requires the artifact to belong to the successful workflow run and commit. It packages regular static files under a generated Build Output API configuration, checks the destination project's name and identifiers, then posts the resulting URL. Archives are limited to 64 MiB uncompressed and 1,024 entries. The publisher accepts the current `index.html`, `assets/` and `site/` layout. Add supported file types explicitly when fixtures or build outputs change. [Build Output API](https://vercel.com/docs/build-output-api)
