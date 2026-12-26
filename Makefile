# SPDX-License-Identifier: Apache-2.0
.DEFAULT_GOAL := help
.PHONY: help iso seed smoke qa-smoke service-smoke vm-smoke check verify
help:
	@echo "make check            Run offline checks without a VM"
	@echo "make service-smoke    Verify HTTP, crash, reboot and signed evidence"
	@echo "make verify           Inspect ISO and QCOW2 media without mounting"
	@printf '%s\n' 'make iso              Build on a dedicated native Linux runner as root' \
	  'make seed KEY=…       Make an enrollment ISO from one Ed25519 public key' \
	  'make smoke            Install and reboot in a temporary QEMU VM on Linux'
	@echo "make qa-smoke         Check public verification fixtures in disposable VMs"
	@echo "make vm-smoke         Launch, grow and restart independent QCOW2 overlays"
iso:
	bash build/iso.sh
seed:
	python3 tools/seed.py "$$KEY"
smoke:
	bash tests/boot.sh
vm-smoke:
	bash tests/vm.sh
qa-smoke:
	bash tests/qa-boot.sh
service-smoke:
	bash tests/service-boot.sh
check:
	@for f in build/*.sh tests/*.sh rootfs/usr/local/lib/superagentos/enroll rootfs/usr/local/lib/superagentos/seed.sh rootfs/usr/local/lib/superagentos/welcome.bash; do bash -n "$$f" || exit 1; done
	bash tests/seed-discovery.sh
	python3 tests/check.py -v
	python3 tests/experience.py -v
	python3 tests/onboarding.py -v
	python3 tests/primitives.py -v
	python3 tests/recursive.py -v
	python3 tests/interfaces.py -v
	python3 tests/mcpfs.py GuestArguments Projection.test_failures Projection.test_projection -v
	python3 tests/broker.py Broker.test_policy Broker.test_limits Broker.test_stream Broker.test_framing Broker.test_https_mcp Broker.test_mcp_framing -v
	python3 tests/verification.py -v
	python3 tests/template.py -v
	PATH="$(CURDIR)/rootfs/usr/local/bin:$$PATH" python3 tests/protocols.py -v
verify:
	bash tests/media.sh
