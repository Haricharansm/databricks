# Crosslake recurring managed service — Azure Marketplace preview

This package is an engineering preview, not a certified or Azure-tested release.
It addresses the ZIP-root error in Partner Center and adds customer-subscription
hosting. Do not upload the GitHub repository ZIP as the deployment package.

## Commercial model

The agreed model is a **recurring management service**. Suggested plan name:
**Crosslake Managed Migration Service**. Remove “Perpetual License” from the draft
plan name and description. Microsoft restricts Azure Application monthly/metered
charges to management fees; software/IP, Azure infrastructure and add-ons cannot
be included in those meters. Customer Azure, Databricks and Fabric consumption
remain separate. No software entitlement or metering API has been fabricated.
A flat monthly managed-service plan does not require this app to emit custom usage
meters. If the business later requires software licensing, reassess the offer model.

Publisher responsibilities must be real and documented: installation support,
monitoring/patching, backup checks, recovery, and agreed support response times.
Define supported regions, business hours, exclusions, service-level terms, privacy
policy, cancellation/data-export policy and pricing before submission. This code
neither sets Partner Center prices nor establishes legal/commercial terms.

## Architecture and boundary

Each installation deploys to one customer's managed resource group in Azure
Public Cloud. A single Ubuntu 24.04 Trusted Launch VM runs three containers:

- Caddy: public HTTPS, automatic certificate issuance/renewal, HTTP redirects.
- OAuth2 Proxy: customer single-tenant Microsoft Entra sign-in plus an explicitly
  allowed security group. Issuer verification stays enabled.
- Crosslake: non-root, read-only container, private Docker network, private proxy
  boundary header, separate persistent `/data` mount. No application port is public. The bounded
  temporary mount permits execution because the bundled converter extracts native
  libraries there; it remains `nosuid,nodev`.

Only TCP 80 (ACME/redirect) and 443 are opened by the network security group.
There is no public SSH rule. The customer retains their own admin key and can use
Azure VM Run Command for recovery. Outbound access is needed to image/package
registries, Entra, certificate authorities, Key Vault, Blob Storage and chosen
migration targets. This preview does not implement private endpoints or restricted
egress. Do not claim a private-network-only deployment.

SQLite stays on a dedicated ext4 managed disk, not an Azure Files/SMB share. The
VM attachment uses `Detach` so a VM replacement does not intentionally delete the
data disk. **Deleting a resource group can still delete its contained resources.**
Daily online SQLite snapshots go to a private Blob container with managed identity,
90-day lifecycle retention and 14-day soft deletion. Storage uses HTTPS, disables
anonymous blob access/shared keys, and uses Azure-managed encryption. Backups are
not a complete VM image and require a restore rehearsal. Local cookie/proxy secrets
and Caddy state are on the data disk; the Entra client secret lives in Key Vault and
is materialized in root-only runtime files. Secrets are not template outputs.

All members of the configured operator group share this customer's migrations and
workspace credentials and can deploy/run reviewed target workloads. There is no
per-user project isolation or reader role. Restrict this group to trusted operators.
There is no publisher-hosted multi-tenant control plane or HA/autoscaling. VM/OS,
container security updates, availability checks and backup alerts are managed-service
operational responsibilities. The timer alone is not an alerting service.

## Build the publisher image and ZIP

From GitHub → Actions → **Azure Marketplace preview package**:

1. Run the workflow on the reviewed commit with `image` empty. It runs tests,
   builds a linux/amd64 image, runs real SQL/SSIS conversion smoke tests, emits an
   SBOM and blocks known fixable High/Critical vulnerabilities before publishing
   a commit-tagged GHCR package. Download and review the security-evidence artifact.
   This scan has not been run locally; its result is a release gate in Actions.
2. Open the GHCR package settings and make that approved release image **Public**.
   This is necessary for anonymous customer pulls. Review third-party engine
   redistribution/licence obligations and scan the image before public release.
3. Copy the immutable `ghcr.io/<publisher>/crosslake@sha256:...` reference from the
   workflow summary. Rerun the workflow with that reference in the `image` input.
4. The workflow checks anonymous pull access, runs tests and Microsoft's ARM
   Template Toolkit, and creates a downloadable artifact. Extract the artifact to
   get **crosslake-azure-managed-app-1.0.0.zip**. Upload that inner ZIP, not the
   GitHub Actions artifact wrapper.

The release ZIP contains exactly these files at its root:

```
mainTemplate.json
createUiDefinition.json
```

Alternatively, after an approved image has been published:

```
python azure/marketplace/verify_public_image.py ghcr.io/PUBLISHER/crosslake@sha256:DIGEST
python azure/marketplace/package.py --image ghcr.io/PUBLISHER/crosslake@sha256:DIGEST --output dist/crosslake-azure-managed-app-1.0.0.zip
```

The digest must be actual lowercase hexadecimal; the examples above are placeholders.
`python azure/marketplace/package.py` without an image builds a **draft** whose
installation form still requires a publisher-provided image digest. It is useful
for inspecting the portal form, not ready for customer preview or certification.
The manifest records that Azure execution and certification are unverified.

Update `generate.py`/runtime source, then run `python azure/marketplace/generate.py`
to refresh the checked-in ARM/UI files. New runtime/image revisions require a new
review, scan, explicit version bump and redeployment strategy. Do not overwrite
an already approved immutable release or assume redeploy updates running containers.

## Customer installation prerequisites

- Azure subscription in the customer's Entra tenant, quota for a supported Dsv5
  VM, and permissions to deploy resources and create scoped role assignments.
- A single-tenant confidential **web** app registration owned by the customer.
  Add security-group claims to ID tokens; use a dedicated operator security group.
  This preview supports the normal token claim path (up to 200 group memberships);
  group overage/Graph fallback is not provisioned and must fail closed.
- A valid client secret value, operator group object ID, and SSH public key.
  Enter secrets only in the secure installation form, never in chat or source.
- Choose a unique `dnsLabel` and Azure region. Add the exact app registration web
  redirect URI **before installation**:
  `https://<dnsLabel>.<region>.cloudapp.azure.com/oauth2/callback`.
  Keep issuer/tenant consistent with the subscription. Consent and conditional
  access requirements remain customer administrator decisions.
- Databricks/Fabric workspaces and data access are separate prerequisites. This
  template does not create them, migrate data or grant target permissions.

For local image builds, Docker must be available. In an enterprise TLS inspection
network, mount its CA as a BuildKit secret, without baking that CA into the image:
`docker build --secret id=build_ca,src=/path/to/combined-ca.pem -t crosslake:test .`.
Production images retain normal certificate verification.

## Partner Center configuration

- Offer: **Azure Application**; plan subtype: **Managed application**.
- Plan name: **Crosslake Managed Migration Service** (recurring management fee).
- Technical version: **1.0.0**, not `1.0`.
- Upload the generated inner ZIP. Follow Microsoft's guidance for Complete mode
  and understand its resource-deletion behavior before redeployment. Never use
  an existing resource group that contains unrelated customer resources.
- Configure actual publisher management access and authorizations in Partner
  Center. Prefer narrowly scoped/JIT access appropriate to the agreed service.
  Tenant IDs, publisher principal IDs and access choices must be real; this
  package does not invent or automatically grant Saxon cross-tenant access.
- A lifecycle notification endpoint is not implemented. Leave it unset if optional;
  do not insert a dummy URL. Do not configure custom billing meters in this release.
- Start with private preview audiences. Do not publish broadly until the acceptance
  checks below and certification are complete. Publisher access choices may become
  immutable after the offer is live; review them deliberately.

## Required Azure acceptance tests

These need a disposable customer-like Azure subscription; local tests cannot
substitute for them. They are not yet recorded as passed.

1. Use the Create UI Definition sandbox. Confirm all field mappings, required
   secrets and location/size availability. Run ARM TTK on the **actual release ZIP**.
2. Run `az deployment group validate` and `what-if` using the extracted template,
   then deploy to a new sandbox resource group with a secure parameter file.
   Do not commit that file or place secret values in command arguments/history.
3. Confirm VM extension provisioning succeeds, HTTPS has a publicly valid
   certificate, unauthenticated requests redirect to Entra, wrong-tenant and
   non-group users are rejected, and group members can use the application.
   Test revoked group membership and session expiry. Check that ports 8765,
   4180 and 22 are unreachable publicly.
4. Assess/convert the synthetic SQL and ProductPackage samples; verify source
   reviews, Fabric handoff, Databricks settings and target sandbox deployment.
   Expected conversion is not proof of output parity; compare results explicitly.
5. Restart containers and the VM; confirm saved runs persist. Trigger a backup
   (`systemctl start crosslake-backup.service` through Run Command), download it
   with authorized identity access and rehearse restore with `restore.py`.
   Verify backup retention, operator access and recovery ownership.
6. Validate upgrades, interrupted conversions, role propagation delays, full disk,
   certificate renewal and failed backup handling. Establish alerting and patch
   procedures; record image vulnerability scan/SBOM and engine licence review.
7. Run a real Partner Center **private preview purchase**, deployment, recurring
   management-fee billing and cancellation. Then complete certification and request
   the final publication approval. Source publication does not publish the offer.

## Operations

Customer-admin channel (Azure VM Run Command), without public SSH:

```
systemctl status crosslake-bootstrap crosslake-app crosslake-proxy crosslake-https
systemctl list-timers crosslake-backup.timer
systemctl start crosslake-backup.service
```

Avoid dumping environment files or identity responses into support logs. OAuth2
request/auth logging is disabled; do not log migrated SQL, target tokens or secrets.
A credential rotation is not automatic: rotate the app-registration credential,
update its Key Vault secret, then use `systemctl restart crosslake-bootstrap.service` through the customer-admin
channel. It retrieves the new secret and restarts the owned containers. Test this before committing to a support SLA. Do not rerun
the entire deployment casually in Complete mode.

To restore a downloaded known-good backup via the customer-admin channel:
`python3 /etc/crosslake/restore.py /secure/path/migration.sqlite3`.
It stops the app, validates the snapshot, retains a pre-restore copy, replaces the
DB atomically and restarts the app. The HTTPS/auth layers can remain up; operators
will see temporary upstream errors. Pause operational use during recovery. Target
jobs already running in Databricks are not undone by a metadata restore.

## Authoritative requirements

- [Managed application plan and management-fee rules](https://learn.microsoft.com/en-us/partner-center/marketplace-offers/azure-app-managed)
- [Azure Application offer planning](https://learn.microsoft.com/en-us/partner-center/marketplace-offers/plan-azure-application-offer)
- [Deployment package and preview planning](https://learn.microsoft.com/en-us/partner-center/marketplace-offers/plan-azure-app-managed-app)
- [Create UI Definition](https://learn.microsoft.com/en-us/azure/azure-resource-manager/managed-applications/create-uidefinition-overview)
- [ARM Template Toolkit](https://github.com/Azure/arm-ttk)
- [Entra provider and group claims](https://oauth2-proxy.github.io/oauth2-proxy/configuration/providers/ms_entra_id/)
