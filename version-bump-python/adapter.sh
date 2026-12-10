# Python (pyproject.toml with a static [project] version, uv.lock). See ../version-bump/version.sh for what an adapter defines.
# shellcheck source=/dev/null
. "$(dirname "${BASH_SOURCE[0]}")/../version-bump/toml.sh"

package_name() { toml_field project name; }
package_version() { toml_field project version; }

with_version() {  # manifest|lock <version> <name>
  if [ "$1" = lock ]; then lock_with_version "$2" "$3"; else toml_with_version project "$2"; fi
}
