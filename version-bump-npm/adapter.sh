# npm (package.json, package-lock.json). See ../version-bump/version.sh for what an adapter defines. jq edits the JSON, so
# nothing from a PR (such as its .npmrc) is run or read as settings.

package_name() { jq -r '.name // ""'; }
package_version() { jq -r '.version // ""'; }

with_version() {  # manifest|lock <version> <name>
  local text indent=(--indent 2)
  text=$(cat)
  # Keep the file's own indentation.
  case $(sed -n '2s/^\([[:space:]]*\).*/\1/p' <<< "$text") in
    $'\t'*) indent=(--tab) ;;
    '    ') indent=(--indent 4) ;;
  esac
  jq "${indent[@]}" --arg v "$2" --arg kind "$1" '
    .version = $v | if $kind == "lock" and .packages[""] then .packages[""].version = $v else . end' <<< "$text"
}
