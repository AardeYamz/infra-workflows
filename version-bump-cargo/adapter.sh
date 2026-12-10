# Cargo (Cargo.toml, Cargo.lock). See ../version-bump/version.sh for what an adapter defines.
# shellcheck source=/dev/null
. "$(dirname "${BASH_SOURCE[0]}")/../version-bump/toml.sh"

package_name() { toml_field package name; }
package_version() { toml_field package version; }

with_version() {  # manifest|lock <version> <name>
  if [ "$1" = lock ]; then lock_with_version "$2" "$3"; else toml_with_version package "$2"; fi
}
