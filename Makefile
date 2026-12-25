# SPDX-License-Identifier: Apache-2.0
.DEFAULT_GOAL := help
.PHONY: help iso seed smoke check verify
help:
	@echo "make check            Run offline checks without a VM"
	@echo "make verify           Inspect ISO, EFI loader and SquashFS without mounting"
	@printf '%s\n' 'make iso              Build on a dedicated native Linux runner as root' \
	  'make seed KEY=…       Make an enrollment ISO from one Ed25519 public key' \
	  'make smoke            Install and reboot in a temporary QEMU VM on Linux'
iso:
	bash build/iso.sh
seed:
	python3 tools/seed.py "$$KEY"
smoke:
	bash tests/boot.sh
check:
	@for f in build/*.sh tests/*.sh rootfs/usr/local/lib/superagentos/enroll; do bash -n "$$f" || exit 1; done
	python3 tests/check.py -v
	PATH="$(CURDIR)/rootfs/usr/local/bin:$$PATH" python3 tests/protocols.py -v
verify:
	bash tests/media.sh
