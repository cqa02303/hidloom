.PHONY: cross-build-host-check rust-build rust-build-no-sccache package deb-package core-deb-package profile-deb-package touch-waveshare-profile-deb keyboard-ver1-profile-deb keyboard-ver0-profile-deb release-candidate-check release-prerelease-plan release-prerelease-publish release-download-verify release-stable-check release-deb-download release-deb-dry-run release-deb-install release-deb-deploy-dry-run release-deb-deploy deb-package-dry-run-01 deb-package-dry-run-02 deb-package-install-01 deb-package-install-02 deb-unit-switch-dry-run-01 deb-unit-switch-dry-run-02 deb-unit-switch-01 deb-unit-switch-02 deb-verify-01 deb-verify-02 deb-verify-smoke-01 deb-verify-smoke-02 deb-deploy-01 deb-deploy-02 package-dry-run-02 package-deploy-02 package-opt-dry-run-02 package-opt-deploy-02 package-deb-dry-run-02 package-deb-deploy-02 package-rollback-dry-run-02 package-rollback-02 sync-01 sync-02 deploy-01 deploy-02 smoke-01 smoke-02 boot-report boot-report-reboot boot-report-01 boot-report-02 boot-report-reboot-01 boot-report-reboot-02 docs-check

DEVICE ?= 02
DEVICE_PROFILE ?= touch-waveshare-8.8
RPI_RUST_TARGET ?= aarch64-unknown-linux-musl
RPI_01 ?= operator@<keyboard-ip>
RPI_02 ?= pi@<keyboard-ip>
BOOT_REPORT_REMOTE ?= $(if $(filter 01,$(DEVICE)),$(RPI_01),$(if $(filter 02,$(DEVICE)),$(RPI_02),$(error unknown DEVICE=$(DEVICE); use DEVICE=01 or DEVICE=02, or set BOOT_REPORT_REMOTE=user@host)))
BOOT_REPORT_LABEL ?= hidloom-$(DEVICE)
RELEASE_DEB_DEFAULT_REMOTE = $(if $(filter 01,$(DEVICE)),$(RPI_01),$(if $(filter 02,$(DEVICE)),$(RPI_02),$(error unknown DEVICE=$(DEVICE); use DEVICE=01 or DEVICE=02, or set RELEASE_DEB_REMOTE=user@host)))
RELEASE_DEB_REMOTE_ARG = --host "$(if $(RELEASE_DEB_REMOTE),$(RELEASE_DEB_REMOTE),$(RELEASE_DEB_DEFAULT_REMOTE))"
RELEASE_REPOSITORY ?= cqa02303/hidloom
RELEASE_PROFILE ?= keyboard-ver1
RELEASE_PACKAGE_ARGS = --repository "$(RELEASE_REPOSITORY)" --profile "$(RELEASE_PROFILE)"

.PHONY: repository-hygiene source-syntax-hygiene development-residue-hygiene generated-binary-hygiene workspace-debris-hygiene workspace-debris-clean workspace-debris-contract local-environment-hygiene local-environment-contract local-environment-migration-plan local-environment-migration-apply public-community-health generated-artifact-check public-export-check public-repository-create-check public-repository-create-plan public-repository-create-audit public-repository-bootstrap-check public-sync-plan public-sync-branch-check public-repository-policy-plan public-repository-policy-audit public-package-rebuild public-buildroot-configure public-buildroot-image public-release-bundle-check license-evidence buildroot-source-prepare buildroot-legal-info-plan buildroot-compliance-lock buildroot-compliance-bundle buildroot-compliance-verify
PUBLIC_EXPORT_DIR ?= /tmp/hidloom-public-export
LICENSE_EVIDENCE_DIR ?= /tmp/hidloom-license-evidence
BUILDROOT_OUTPUT ?= development/artifacts/buildroot-m6-output
BUILDROOT_COMPLIANCE ?= development/artifacts/hidloom-buildroot-m6-compliance.tar.zst
LOCAL_ENV_MIGRATION_CONFIRM ?=

cross-build-host-check:
	HIDLOOM_RPI_DEVICE=$(DEVICE) development/tools/cross_build_host_check.sh --target $(RPI_RUST_TARGET)

repository-hygiene:
	python3 development/tools/repository_hygiene.py
	python3 development/tests/test_repository_hygiene.py

source-syntax-hygiene:
	python3 development/tools/source_syntax_hygiene.py
	python3 development/tests/test_source_syntax_hygiene.py

development-residue-hygiene:
	python3 development/tools/development_residue_hygiene.py
	python3 development/tests/test_development_residue_hygiene.py

generated-binary-hygiene:
	python3 development/tools/generated_binary_hygiene.py
	python3 development/tests/test_generated_binary_hygiene.py

workspace-debris-hygiene:
	python3 development/tools/workspace_debris_hygiene.py

workspace-debris-clean:
	python3 development/tools/workspace_debris_hygiene.py --clean

workspace-debris-contract:
	python3 development/tests/test_workspace_debris_hygiene.py

local-environment-hygiene:
	python3 development/tools/local_environment_hygiene.py

local-environment-contract:
	python3 development/tests/test_local_environment_hygiene.py

local-environment-migration-plan:
	python3 development/tools/local_environment_hygiene.py --rewrite-retired-keys

local-environment-migration-apply:
	@test "$(LOCAL_ENV_MIGRATION_CONFIRM)" = "REWRITE-LOCAL-ENV-KEYS" || { echo 'set LOCAL_ENV_MIGRATION_CONFIRM=REWRITE-LOCAL-ENV-KEYS' >&2; exit 1; }
	python3 development/tools/local_environment_hygiene.py --rewrite-retired-keys --apply --confirm "$(LOCAL_ENV_MIGRATION_CONFIRM)"

public-community-health:
	python3 development/tools/public_community_health.py
	python3 development/tests/test_public_community_health.py

generated-artifact-check:
	python3 development/tests/test_kicad_generation.py

public-export-check: repository-hygiene source-syntax-hygiene development-residue-hygiene generated-binary-hygiene workspace-debris-hygiene workspace-debris-contract local-environment-contract public-community-health generated-artifact-check
	python3 development/tools/public_export.py $(PUBLIC_EXPORT_DIR) --draft --force
	python3 development/tests/test_public_export.py
	python3 development/tests/test_public_export_bundle.py
	python3 development/tests/test_public_buildroot_rebuild.py
	python3 development/tests/test_public_reference_audit.py
	python3 development/tests/test_buildroot_compliance_bundle.py
	python3 development/tests/test_public_release_bundle.py
	python3 development/tests/test_public_repository_create.py
	python3 development/tests/test_public_repository_bootstrap.py
	python3 development/tests/test_public_sync_branch.py
	python3 development/tests/test_public_release_readiness.py
	python3 development/tests/test_public_repository_policy.py
	python3 $(PUBLIC_EXPORT_DIR)/development/tools/public_release_readiness.py $(PUBLIC_EXPORT_DIR) --channel source-public

public-sync-plan: public-export-check
	python3 $(PUBLIC_EXPORT_DIR)/development/tools/public_sync_plan.py $(PUBLIC_EXPORT_DIR) --channel source-public

public-repository-create-check:
	python3 development/tests/test_public_repository_create.py

public-repository-create-plan:
	python3 development/tools/public_repository_create.py plan

public-repository-create-audit:
	python3 development/tools/public_repository_create.py audit

public-repository-bootstrap-check:
	python3 development/tests/test_public_repository_bootstrap.py

public-sync-branch-check:
	python3 development/tests/test_public_sync_branch.py

public-repository-policy-plan:
	python3 development/tools/public_repository_policy.py plan

public-repository-policy-audit:
	python3 development/tools/public_repository_policy.py audit

public-package-rebuild:
	development/tools/public_build_rehearsal.sh --package

public-buildroot-configure:
	development/tools/public_build_rehearsal.sh --buildroot-configure

public-buildroot-image:
	development/tools/public_build_rehearsal.sh --buildroot-image

public-release-bundle-check:
	python3 development/tests/test_buildroot_compliance_bundle.py
	python3 development/tests/test_public_release_bundle.py

license-evidence:
	python3 development/tools/collect_license_evidence.py $(LICENSE_EVIDENCE_DIR)

buildroot-legal-info-plan:
	python3 development/tools/buildroot_legal_info.py --output $(BUILDROOT_OUTPUT)

buildroot-compliance-lock:
	python3 development/tools/buildroot_compliance_bundle.py lock --refresh

buildroot-compliance-bundle:
	python3 development/tools/buildroot_compliance_bundle.py build --fetch-missing --output $(BUILDROOT_COMPLIANCE)

buildroot-compliance-verify:
	python3 development/tools/buildroot_compliance_bundle.py verify $(BUILDROOT_COMPLIANCE)

rust-build:
	development/tools/build_rpi_rust.sh --target $(RPI_RUST_TARGET)

rust-build-no-sccache:
	development/tools/build_rpi_rust.sh --target $(RPI_RUST_TARGET) --no-sccache

package:
	development/packaging/build_release_bundle.sh --allow-dirty

deb-package:
	development/packaging/build_deb_package.sh --build-bundle

core-deb-package:
	development/packaging/build_deb_package.sh --build-bundle --package-id hidloom-core

profile-deb-package:
	development/packaging/build_device_profile_deb.sh --profile $(DEVICE_PROFILE)

touch-waveshare-profile-deb:
	$(MAKE) DEVICE_PROFILE=touch-waveshare-8.8 profile-deb-package

keyboard-ver1-profile-deb:
	$(MAKE) DEVICE_PROFILE=keyboard-ver1 profile-deb-package

keyboard-ver0-profile-deb:
	$(MAKE) DEVICE_PROFILE=keyboard-ver0-prototype profile-deb-package

release-candidate-check:
	development/packaging/release_candidate_check.sh

release-prerelease-plan:
	development/packaging/publish_github_prerelease.sh

release-prerelease-publish:
	development/packaging/publish_github_prerelease.sh --execute

release-download-verify:
	@if [ -z "$(RELEASE_TAG)" ]; then echo "set RELEASE_TAG=v0.0.<rev>+git<sha>"; exit 2; fi
	development/packaging/verify_github_release_assets.sh --tag "$(RELEASE_TAG)" $(RELEASE_PACKAGE_ARGS)

release-stable-check:
	@if [ -z "$(RELEASE_TAG)" ]; then echo "set RELEASE_TAG=v0.0.<rev>+git<sha>"; exit 2; fi
	development/packaging/check_github_release_stable_ready.sh --tag "$(RELEASE_TAG)" $(RELEASE_PACKAGE_ARGS)

release-deb-download:
	@if [ -z "$(RELEASE_TAG)" ]; then echo "set RELEASE_TAG=v0.0.<rev>+git<sha>"; exit 2; fi
	development/packaging/install_github_release_deb.sh --tag "$(RELEASE_TAG)" $(RELEASE_PACKAGE_ARGS)

release-deb-dry-run:
	@if [ -z "$(RELEASE_TAG)" ]; then echo "set RELEASE_TAG=v0.0.<rev>+git<sha>"; exit 2; fi
	development/packaging/install_github_release_deb.sh --tag "$(RELEASE_TAG)" $(RELEASE_PACKAGE_ARGS) $(RELEASE_DEB_REMOTE_ARG) --dry-run

release-deb-install:
	@if [ -z "$(RELEASE_TAG)" ]; then echo "set RELEASE_TAG=v0.0.<rev>+git<sha>"; exit 2; fi
	development/packaging/install_github_release_deb.sh --tag "$(RELEASE_TAG)" $(RELEASE_PACKAGE_ARGS) $(RELEASE_DEB_REMOTE_ARG) --install

release-deb-deploy-dry-run:
	@if [ -z "$(RELEASE_TAG)" ]; then echo "set RELEASE_TAG=v0.0.<rev>+git<sha>"; exit 2; fi
	development/packaging/deploy_github_release_deb.sh --tag "$(RELEASE_TAG)" $(RELEASE_PACKAGE_ARGS) $(RELEASE_DEB_REMOTE_ARG) --dry-run

release-deb-deploy:
	@if [ -z "$(RELEASE_TAG)" ]; then echo "set RELEASE_TAG=v0.0.<rev>+git<sha>"; exit 2; fi
	development/packaging/deploy_github_release_deb.sh --tag "$(RELEASE_TAG)" $(RELEASE_PACKAGE_ARGS) $(RELEASE_DEB_REMOTE_ARG) --install

deb-package-dry-run-01:
	development/packaging/deploy_deb_package.sh --device 01 --dry-run --apt

deb-package-dry-run-02:
	development/packaging/deploy_deb_package.sh --device 02 --dry-run --apt

deb-package-install-01:
	development/packaging/deploy_deb_package.sh --device 01 --install --apt

deb-package-install-02:
	development/packaging/deploy_deb_package.sh --device 02 --install --apt

deb-unit-switch-dry-run-01:
	development/packaging/deploy_deb_unit_switch.sh --device 01 --dry-run

deb-unit-switch-dry-run-02:
	development/packaging/deploy_deb_unit_switch.sh --device 02 --dry-run

deb-unit-switch-01:
	development/packaging/deploy_deb_unit_switch.sh --device 01 --profile keyboard-ver1 --restart

deb-unit-switch-02:
	development/packaging/deploy_deb_unit_switch.sh --device 02 --profile keyboard-ver1 --restart

deb-verify-01:
	development/packaging/deploy_deb_verify.sh --device 01

deb-verify-02:
	development/packaging/deploy_deb_verify.sh --device 02

deb-verify-smoke-01:
	development/packaging/deploy_deb_verify.sh --device 01 --smoke

deb-verify-smoke-02:
	development/packaging/deploy_deb_verify.sh --device 02 --smoke

deb-deploy-01: deb-package deb-package-install-01 deb-unit-switch-01 deb-verify-smoke-01

deb-deploy-02: deb-package deb-package-install-02 deb-unit-switch-02 deb-verify-smoke-02

package-dry-run-02:
	development/packaging/deploy_release_bundle.sh --device 02 --dry-run

package-deploy-02:
	development/packaging/deploy_release_bundle.sh --device 02 --restart

package-opt-dry-run-02:
	development/packaging/deploy_release_bundle.sh --device 02 --opt-release --dry-run

package-opt-deploy-02:
	development/packaging/deploy_release_bundle.sh --device 02 --opt-release --restart

package-deb-dry-run-02:
	development/packaging/deploy_release_bundle.sh --device 02 --deb-layout --dry-run

package-deb-deploy-02:
	development/packaging/deploy_release_bundle.sh --device 02 --deb-layout --restart

package-rollback-dry-run-02:
	development/packaging/deploy_release_rollback.sh --device 02 --previous --dry-run

package-rollback-02:
	development/packaging/deploy_release_rollback.sh --device 02 --previous --restart

sync-01:
	development/tools/sync_rpi_checkout.sh --device 01

sync-02:
	development/tools/sync_rpi_checkout.sh --device 02

deploy-01:
	development/tools/deploy_rpi_rust.sh --device 01 --target $(RPI_RUST_TARGET) --restart

deploy-02:
	development/tools/deploy_rpi_rust.sh --device 02 --target $(RPI_RUST_TARGET) --restart

smoke-01:
	development/tools/deploy_rpi_rust.sh --device 01 --target $(RPI_RUST_TARGET) --smoke

smoke-02:
	development/tools/deploy_rpi_rust.sh --device 02 --target $(RPI_RUST_TARGET) --smoke

boot-report:
	python3 development/tools/remote_boot_baseline_collect.py $(BOOT_REPORT_REMOTE) --label $(BOOT_REPORT_LABEL) --samples 1 --sudo

boot-report-reboot:
	python3 development/tools/remote_boot_baseline_collect.py $(BOOT_REPORT_REMOTE) --label $(BOOT_REPORT_LABEL) --samples 1 --sudo --reboot-before-sample

boot-report-01:
	$(MAKE) DEVICE=01 boot-report

boot-report-02:
	$(MAKE) DEVICE=02 boot-report

boot-report-reboot-01:
	$(MAKE) DEVICE=01 boot-report-reboot

boot-report-reboot-02:
	$(MAKE) DEVICE=02 boot-report-reboot

docs-check:
	python3 development/tests/test_docs_links.py
	python3 development/tests/test_tools_readme.py
buildroot-source-prepare:
	python3 development/tools/buildroot_source_prepare.py
