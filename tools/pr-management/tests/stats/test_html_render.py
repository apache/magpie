# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.  The ASF licenses this file
# to you under the Apache License, Version 2.0 (the
# "License"); you may not use this file except in compliance
# with the License.  You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.

"""Tests for the HTML render helpers (the stats spec)."""

from pr_management.stats import build, dashboard

from .helpers import classify_all, comment, make_ctx, make_pr


def test_partial_banner_appears_only_when_fetch_was_incomplete():
    ctx = make_ctx()
    with_banner = dashboard.render_title(ctx, partial_fetch=True)
    without_banner = dashboard.render_title(ctx, partial_fetch=False)

    assert "INCOMPLETE DATA" in with_banner
    assert 'class="warn"' in with_banner
    assert "INCOMPLETE DATA" not in without_banner


def test_title_renders_repo_and_viewer():
    ctx = make_ctx(repo="apache/airflow", viewer="potiuk")
    out = dashboard.render_title(ctx)
    assert "apache/airflow" in out
    assert "@potiuk" in out


def test_recommendations_empty_state():
    out = dashboard.render_recommendations([])
    assert "No urgent actions detected" in out


def test_recommendations_render_titles_and_actions():
    recs = [
        {
            "priority": "high",
            "icon": "🔥",
            "title": "Triage 3 PRs",
            "detail": "do it",
            "action": "/magpie-pr-management:pr-triage",
            "count": 3,
        }
    ]
    out = dashboard.render_recommendations(recs)
    assert "Triage 3 PRs" in out
    assert "/magpie-pr-management:pr-triage" in out
    assert 'class="action high"' in out


def test_hero_rows_show_counts():
    hero = {
        "open_total": 42,
        "non_drafts": 30,
        "drafts": 12,
        "contribs": 25,
        "collabs": 17,
        "ready": 5,
        "untriaged": 8,
        "untriaged_4w": 2,
        "qc_triaged": 10,
        "defacto": 9,
        "ai_triaged": 6,
        "bots": 3,
        "bots_dependabot": 2,
        "bots_other": 1,
        "contrib_nondraft_total": 20,
    }
    health = ("✅ Healthy", "#56d364")
    saved = dashboard.render_hero_rows(hero, health)
    assert "21.4% of open non-bot PRs (engaged, no marker)" in saved
    assert "23.8% of open non-bot PRs (Quality Criteria marker)" in saved

    out = dashboard.render_hero_rows(hero, health, coverage={"defacto": 4, "qc_triaged": 3})
    assert '>4</div><div class="sub">20.0% of contributor non-drafts (engaged, no marker)' in out
    assert '>3</div><div class="sub">15.0% of contributor non-drafts (Quality Criteria marker)' in out
    assert '>6</div><div class="sub">AI-assisted · 60.0% of marked open non-bot PRs (10 total)' in out
    assert "42" in out
    assert "✅ Healthy" in out
    assert "Backlog state" in out


def test_triage_cards_count_only_non_draft_contributor_prs():
    ctx = make_ctx()
    ai_marker = f"{ctx['triage_marker']}\n{ctx['ai_footer']}"
    prs = [
        make_pr(1, comments=[comment("Reviewed")]),
        make_pr(
            2,
            comments=[
                comment(ctx["triage_marker"]),
                comment("Updated", author="contributor", assoc="CONTRIBUTOR", days_ago=1),
            ],
        ),
        make_pr(3, assoc="MEMBER", comments=[comment("Reviewed")]),
        make_pr(4, is_draft=True, comments=[comment("Reviewed")]),
        make_pr(5),
        make_pr(6, comments=[comment("Reviewed")]),
        make_pr(7, assoc="MEMBER", comments=[comment(ai_marker)]),
        make_pr(8, is_draft=True, comments=[comment(ai_marker)]),
        make_pr(9, author="dependabot", comments=[comment(ai_marker)]),
    ]
    classified = classify_all(prs, ctx)
    result = dashboard.assemble(ctx, classified, [], {}, {})

    assert '>2</div><div class="sub">50.0% of contributor non-drafts (engaged, no marker)' in result["html"]
    assert (
        '>1</div><div class="sub">25.0% of contributor non-drafts (Quality Criteria marker)' in result["html"]
    )

    assert (
        '>2</div><div class="sub">AI-assisted · 66.7% of marked open non-bot PRs (3 total)' in result["html"]
    )

    summary = "8 open · 3 triaged (37.5%) · 1 responded (33.3% of triaged)"
    assert summary in result["html"]
    assert summary in build.render_markdown(result, ctx)
    assert result["intermediates"]["engaged_count"] == 8
    assert result["intermediates"]["hero"] == dashboard.compute_hero_counts(classified, ctx["now"])
    assert "contributor_coverage" not in result["intermediates"]["hero"]
    assert result["intermediates"]["hero"]["qc_triaged"] == 3
    assert result["intermediates"]["hero"]["defacto"] == 4


def test_collaborator_engagement_does_not_raise_contributor_coverage():
    ctx = make_ctx()
    prs = [
        make_pr(1),
        make_pr(2),
        make_pr(3, assoc="MEMBER", comments=[comment("Reviewed")]),
    ]
    result = dashboard.assemble(ctx, classify_all(prs, ctx), [], {}, {})

    assert '>0</div><div class="sub">0.0% of contributor non-drafts (engaged, no marker)' in result["html"]
    assert result["intermediates"]["hero"]["defacto"] == 1
    assert "0 responded (0.0% of triaged)" in result["html"]


def test_triage_cards_without_non_draft_contributor_prs():
    ctx = make_ctx()
    prs = [
        make_pr(1, assoc="MEMBER", comments=[comment("Reviewed")]),
        make_pr(2, is_draft=True, comments=[comment(ctx["triage_marker"])]),
    ]
    result = dashboard.assemble(ctx, classify_all(prs, ctx), [], {}, {})

    assert (
        '>0</div><div class="sub">0.0% of contributor non-drafts (Quality Criteria marker)' in result["html"]
    )
    assert '>0</div><div class="sub">0.0% of contributor non-drafts (engaged, no marker)' in result["html"]
    assert result["intermediates"]["hero"]["defacto"] == 1
    assert result["intermediates"]["hero"]["qc_triaged"] == 1


def test_html_escaping_in_title():
    ctx = make_ctx(repo="a/<script>", viewer="x")
    out = dashboard.render_title(ctx)
    assert "<script>" not in out
    assert "&lt;script&gt;" in out
