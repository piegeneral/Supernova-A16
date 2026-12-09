# Supernova-A16

![GitHub Actions Workflow Status](https://img.shields.io/github/actions/workflow/status/piegeneral/Supernova-A16/build.yaml?style=for-the-badge)

**Experimental Apple A16 / iPhone 15 emulation research project.**

Supernova-A16 is an experimental effort to develop Apple A16 platform support and investigate the boot path needed for genuine iPhone 15 software. It is based on heavily modified QEMU code and related Apple-platform emulation work.

The project is a work in progress. Successful compilation or emulator startup does not mean that the iPhone 15 firmware, XNU kernel, or SpringBoard has booted. Hardware support and boot functionality must be verified through actual tests.

## Project goals

- Improve Apple A16 (T8120) platform support.
- Use verified iPhone 15 (D37AP) firmware and device-tree information where available.
- Develop and test the early boot path, including useful serial/UART diagnostics.
- Work toward a genuine iOS kernel boot and, ultimately, SpringBoard.

## Credits and acknowledgements

Supernova-A16 builds on prior open-source work, including the QEMU project and the Apple-platform emulation work contributed by the **ChefKiss Inferno** developers. Their work provided an important starting point for this project. We thank the original authors and contributors.

Supernova-A16 is an independent derivative project. It is not the ChefKiss Inferno project, and the ChefKiss Inferno developers are not responsible for Supernova-A16 or its changes. Please retain the applicable upstream copyright notices and license terms when using or redistributing covered code.

## Licensing and legal notices

Supernova-A16 contains code derived from projects with their own licenses and copyright holders. The applicable license for each component and the notices included with that component continue to apply. See [LICENSE](./LICENSE) and the relevant source-file notices for details.

QEMU is a project associated with its own authors and contributors; QEMU and its developers are not affiliated with Supernova-A16.

Apple and iPhone are trademarks of Apple Inc. Apple is not affiliated with, does not endorse, and has not approved Supernova-A16.

This software is provided "as is", without warranty of any kind. Users are responsible for complying with applicable laws, licenses, and agreements when using or modifying it.
