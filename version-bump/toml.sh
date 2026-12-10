# Shared by the Cargo and Python adapters: both keep the version in a TOML table, and their lock files list the package as
# a [[package]] entry with `name` then `version`.

toml_field() {  # <table> <key>: its value in the TOML on stdin
  awk -v table="[$1]" -v key="$2" '/^\[/ { p = $1 == table } p && $1 == key { gsub(/"/, "", $3); print $3; exit }'
}

toml_with_version() {  # <table> <version>: the manifest on stdin with that table's version replaced
  awk -v table="[$1]" -v v="$2" '/^\[/ { p = $1 == table || $1 == table "\r" }
    p && /^version *=/ { sub(/"[^"]*"/, "\"" v "\"") } { print }'
}

# The lock file on stdin with the package's version replaced. Names match as PyPI normalises them (uv.lock does); a Cargo
# name that differs only in - and _ cannot be published beside it.
lock_with_version() {  # <version> <name>
  awk -v v="$1" -v name="$2" 'function norm(s) { gsub(/["\r]/, "", s); s = tolower(s); gsub(/[-_.]+/, "-", s); return s }
    /^name *=/ { mine = norm($3) == norm(name) }
    mine && /^version *=/ { sub(/"[^"]*"/, "\"" v "\""); mine = 0 } { print }'
}
