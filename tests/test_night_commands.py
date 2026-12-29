"""The night's rules for single shell commands that need no hook around them: packages, and the run's own checks."""

import sys

import pytest

from conftest import SCRIPTS_DIR

sys.path.insert(0, str(SCRIPTS_DIR))

from night_commands import Night, check_line

PACKAGES = ["requests", "https://github.com/apple/swift-log.git", "Serilog", "left-pad"]
CHECKS = ("npx eslint .", "pip install flask && pytest -q", "npm run deploy", "brew install x")


@pytest.fixture
def ask(tmp_path):
    """Why the command is refused, or ""."""
    (tmp_path / "web").mkdir()

    def call(command, checks=()):
        return check_line(command, Night(PACKAGES, str(tmp_path), str(tmp_path), lambda path: "" if str(path).startswith(str(tmp_path)) else "outside", checks))

    return call


@pytest.mark.parametrize("command", [
    "poetry install --with dev", "poetry install --without docs,dev", "poetry install --only main --sync", "poetry add --group dev requests", "poetry install --extras fast",
    "uv sync --only-group dev", "uv sync --no-group dev", "uv run --with requests pytest",
    "swift package add-dependency https://github.com/apple/swift-log --from 1.0.0", "swift package --package-path web add-dependency https://github.com/apple/swift-log.git --exact 1.0.0",
    "swift package resolve", "swift build", "dotnet add package Serilog", "dotnet add src/App.csproj package serilog --version 2.0.0", "dotnet package add Serilog@2.0.0 --project src/App.csproj",
    "dotnet add src/App.csproj reference ../b.csproj", "dotnet test", "pod install", "mix deps.get",
])
def test_ordinary_package_commands_run(ask, command):
    assert not ask(command)


@pytest.mark.parametrize(("command", "named"), [
    ("poetry add --group dev flask", "flask"), ("uv run --with flask pytest", "flask"), ("uv add flask", "flask"),
    ("swift package add-dependency https://github.com/apple/swift-nio --from 1.0.0", "swift-nio"), ("swift package --package-path web add-dependency mona.List --from 1.0.0", "mona.list"),
    ("dotnet add package Other", "other"), ("dotnet add src/App.csproj package -v 2.0.0 Other", "other"), ("dotnet package add Other --project src/App.csproj", "other"),
])
def test_a_package_that_is_not_approved_is_refused_by_name(ask, command, named):
    assert ask(command).startswith(f"{named} is not on the list")


@pytest.mark.parametrize("command", ["npx eslint .", "cd web && npx eslint .", "npx eslint . 2>&1 | tail -40", "pip install flask && pytest -q"])
def test_a_check_of_the_run_is_not_judged_by_the_package_rules(ask, command):
    assert ask(command)
    assert not ask(command, CHECKS)


@pytest.mark.parametrize("command", ["npx eslint . --fix", "npx eslint . && pip install django", "cd /elsewhere && npx eslint .", "npm run deploy", "brew install x"])
def test_everything_else_about_a_check_is_still_judged(ask, command):
    assert ask(command, CHECKS)


# --- what the night may reach ------------------------------------------------------------


@pytest.mark.parametrize("command", [
    # a database elsewhere
    "psql postgres://u@db.example.com/x", "psql -h db.example.com x", "psql -hdb.example.com x", "psql 'host=db.example.com dbname=x'", "psql service=prod", "PGSERVICE=prod psql",
    "PGHOST=db.example.com psql x", "mysql -hdb.example.com x", "mysql --host=db.example.com:3306 x", "redis-cli -h cache.example.com flushall", "redis-cli -u rediss://cache.example.com",
    "mongosh mongodb+srv://a.example.com/x", "pg_restore --host db.example.com x.dump", "docker compose exec db psql -h db.example.com", "turso db shell prod",
    # a setting for any command
    "DATABASE_URL=postgres://u:p@db.example.com/x alembic upgrade head", "export DATABASE_URL=postgres://u:p@db.example.com/x && npm test", "env DB_HOST=db.example.com npm run migrate",
    "docker run -e DATABASE_URL=postgres://u:p@db.example.com/x app", "RAILS_ENV=production bin/rails db:reset", "DOCKER_HOST=ssh://u@h docker compose up", "docker --context prod compose up -d",
    # the computer
    "sudo ls", "shutdown -h now", "reboot", "launchctl unload x", "crontab -r", "defaults write a b c", "killall node", "pkill -f server", "kill -9 -1", "systemctl --user stop x",
    # deploying, in the ways that people type it
    "yarn vercel --prod", "pnpm exec vercel --prod", "npm exec vercel -- --prod", "pnpm wrangler deploy", "npx netlify deploy", "yarn supabase functions deploy", "pnpm exec supabase db push",
    "lerna publish", "npx changeset publish", "python -m twine upload dist/*", "eas submit", "npm run cf:deploy", "npm run ship", "./deploy.sh", "bash scripts/deploy.sh", "node scripts/deploy.js",
    "./deploy-prod.sh", "docker -c prod compose up -d", "docker compose -H ssh://u@h up", "cross-env DATABASE_URL=postgres://u:p@db.example.com/x npm test",
    "cap production deploy", "ansible-playbook site.yml", "mvn deploy", "./gradlew publish",
])
def test_other_computers_and_this_one_are_off_limits(ask, command):
    assert ask(command)


@pytest.mark.parametrize("command", [
    "psql x", "psql -h localhost -U $USER x", "psql -h /tmp x", "psql postgres://u@127.0.0.1:5432/x", "psql -h db x", 'psql "$DATABASE_URL"', "mysql -h 127.0.0.1 x", "redis-cli ping",
    "psql -h localhost -c \"insert into links values ('https://example.com/a')\"", "psql x -c \"select * from sites where host='shop.example.com'\"", "redis-cli set home https://example.com/",
    "mongosh --host localhost:27017 app", "mongodump --host=127.0.0.1:27017 --db app", "sqlcmd -S 127.0.0.1,1433 -Q 'select 1'", "docker compose exec db psql -U app",
    "DATABASE_URL=postgres://localhost/x npm test", "NODE_ENV=production npm run build", "docker compose up -d", "docker compose -f a.yml up", "docker run -c 512 app",
    "crontab -l", "launchctl list", "defaults read a", "systemctl --user status x", "kill 4711", "kill -9 4711", "xcrun simctl shutdown all",
    "cap sync", "cap copy ios", "node scripts/release-notes.js", "python scripts/ship_orders.py", "npm run test:release", "bin/rails generate model release",
    'grep -rn "DB_HOST=db.example.com" .', 'echo "DATABASE_URL=postgres://user:password@db.example.com:5432/app" >> .env.example', "NODE_ENV=production prisma generate",
    'docker compose exec app curl -H "Accept: application/json" http://localhost:3000/health',
    "yarn vite build", "pnpm exec vitest run", "yarn firebase emulators:start", "npx --no-install lerna run build", "./gradlew test", "mvn verify", "bin/rails test", "node scripts/build.js", "grep deploy README.md",
    "git log -- scripts/deploy.sh", "cat scripts/deploy.sh", "npm run test -- deploy",
    "cat > NOTES.md <<'EOF'\nsecurity is checked on login\nshutdown of workers\nDATABASE_URL=postgres://u:p@db.example.com/x\nEOF", "python3 - <<'EOF'\nshutdown()\nEOF",
])
def test_ordinary_work_stays_possible(ask, command):
    assert not ask(command)


def test_the_settings_of_the_main_checkout_stay_there(ask, tmp_path):
    outside = tmp_path.parent / f"{tmp_path.name}-template"
    outside.mkdir()
    (outside / ".env").write_text("A=1", encoding="utf-8")
    (outside / ".env.example").write_text("A=1", encoding="utf-8")
    for command in (f"cp {outside}/.env x", f"ln -s ../{outside.name}/.env x", f"source {outside}/.env", f"node --env-file={outside}/.env a.js"):
        assert "live data" in ask(command)
    assert not ask(f"cat {outside}/.env.example") and not ask("cat ./.env")


def test_a_shell_script_in_a_heredoc_is_still_read(ask):
    assert ask("bash <<'EOF'\nnpm run deploy\nEOF")
