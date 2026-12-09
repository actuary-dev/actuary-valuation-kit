"""The operator app: validate a book, run it as a job, watch it, compare base and shock,
trace an amount to its policies and download the redacted run record.

Start it with `python -m avk.ui` (the `ui` extra). Settings come from the environment:
`AVK_JOB_STORE`, `AVK_APPROVALS` and `AVK_OPERATOR_VISIBILITY` (see `docs/operator.md`).
"""

from datetime import date

import streamlit as st

from avk import api
from avk.ui import logic

st.set_page_config(page_title="AVK operator", layout="wide")
config = logic.settings()

with st.sidebar:
    st.title("AVK operator")
    store = st.text_input("Job store", value=config.store)
    register = st.text_input("Approval register", value=config.register)
    st.caption(f"Policy visibility: {config.visibility} (set by AVK_OPERATOR_VISIBILITY)")
    st.caption(f"Engine {api.version()}")

run_tab, watch_tab, compare_tab, trace_tab, approvals_tab = st.tabs(
    ["Validate and run", "Progress", "Compare", "Trace", "Approvals"]
)

with run_tab:
    run_file = st.text_input("Run file", key="run_file")
    root = st.text_input("Root folder (optional)", key="root")
    if st.button("Validate"):
        checked = logic.validate(run_file, root)
        for line in checked.lines:
            (st.success if checked.ok else st.error)(line)
        if checked.ok:
            for line in logic.assumption_lines(run_file, register):
                st.info(line)
    mode = st.radio(
        "Run as",
        ["governed", "research", "plain"],
        horizontal=True,
        help="governed: refused unless the assumption set is approved for the basis; "
        "research: any set, labelled as research; plain: no assumption-set check",
    )
    basis = st.text_input("Basis (governed runs)", value="be")
    if st.button("Launch job"):
        job_id, message = logic.launch(
            run_file, mode=mode, basis=basis, store=store, register=register, root=root
        )
        (st.success if job_id else st.error)(message)
        if job_id:
            st.session_state["job_id"] = job_id

with watch_tab:
    table = logic.jobs(store)
    if table.height == 0:
        st.info("No jobs in this store yet.")
    else:
        choices = table["Job"].to_list()
        chosen = st.session_state.get("job_id")
        selected = st.selectbox(
            "Job", choices, index=choices.index(chosen) if chosen in choices else 0
        )
        watched = str(selected)
        st.session_state["job_id"] = watched

        @st.fragment(run_every=2.0)
        def watch(job_id: str = watched) -> None:
            found = logic.progress(job_id, store)
            st.progress(found.fraction, text=found.text)
            if found.state == "interrupted" and st.button("Resume"):
                api.resume_job(job_id, store=store, detach=True)
            if found.state in ("queued", "running") and st.button("Cancel"):
                api.cancel_job(job_id, store=store)
            for line in logic.governance_lines(job_id, store, register):
                st.write(line)

        watch()
        st.dataframe(table, hide_index=True)

with compare_tab:
    job_id = st.session_state.get("job_id")
    if not job_id:
        st.info("Choose a job on the Progress tab.")
    else:
        try:
            names = logic.scenarios(job_id, store)
            other = st.text_input("Shock job (blank: a case of this job)", key="shock_job")
            base_case = st.selectbox("Base scenario", names, index=0)
            cases = [n for n in names if n != base_case] if not other else ["Base"]
            shock_case = st.selectbox("Shock scenario", cases) if cases else None
            step = int(st.number_input("Projection step", min_value=0, value=1, step=1))
            comparison = api.compare_jobs(
                job_id,
                other or None,
                store=store,
                base_scenario=base_case,
                shock_scenario=shock_case,
                step=step,
            )
        except api.AvkError as error:
            st.error(f"{type(error).__name__}: {error}")
        else:
            st.session_state["comparison"] = comparison
            for line in logic.side_lines(comparison):
                (st.warning if line.startswith(("STALE", "Warning")) else st.write)(line)
            first = logic.first_measure(comparison.rows)
            if first is not None:
                row = comparison.row(comparison.rows["Product"][0], first)
                st.metric(
                    first,
                    f"{row['Shock']:,.2f}" if row["Shock"] is not None else "-",
                    f"{row['Change']:,.2f}" if row["Change"] is not None else None,
                )
            changed = st.checkbox("Hide measures that are zero in both", value=True)
            st.dataframe(logic.comparison_table(comparison, changed_only=changed), hide_index=True)

with trace_tab:
    job_id = st.session_state.get("job_id")
    if not job_id:
        st.info("Choose a job on the Progress tab.")
    else:
        try:
            names = logic.scenarios(job_id, store)
            manifest = api.job_manifest(job_id, store=store)
            product = st.selectbox("Product", manifest["run"]["products"])
            scenario = st.selectbox("Scenario", names, key="trace_scenario")
            dictionary = api.output_dictionary([product])
            measures = dictionary.filter(dictionary["Table"] != "seriatim")
            measure_names = [m for m in measures["Output"].to_list() if m != "Projection_Step"]
            default = (
                measure_names.index(logic.FIRST_MEASURE)
                if logic.FIRST_MEASURE in measure_names
                else 0
            )
            measure = st.selectbox("Measure", measure_names, index=default)
            step = int(st.number_input("Step", min_value=0, value=1, step=1, key="trace_step"))
            policy = st.text_input("Policy (optional)", key="trace_policy") or None
            trace = api.trace_amount(
                job_id,
                store=store,
                product=product,
                measure=measure,
                step=step,
                scenario=scenario,
                policy=policy,
                visibility=config.visibility,
            )
        except api.AvkError as error:
            st.error(f"{type(error).__name__}: {error}")
        else:
            st.session_state["trace"] = trace
            for line in logic.trace_lines(trace):
                st.write(line)
            if trace.policies is not None:
                st.dataframe(trace.policies, hide_index=True)

    job_id = st.session_state.get("job_id")
    if job_id:
        try:
            data = logic.record_bytes(
                job_id,
                store=store,
                register=register,
                comparison=st.session_state.get("comparison"),
                trace=st.session_state.get("trace"),
            )
        except api.AvkError as error:
            st.caption(f"No run record yet: {error}")
        else:
            st.download_button(
                "Download the redacted run record",
                data,
                file_name=f"{job_id}-record.json",
                mime="application/json",
            )

with approvals_tab:
    st.dataframe(logic.history_table(register), hide_index=True)
    with st.form("approve"):
        st.write("Approve the assumption set of a run file")
        target = st.text_input("Run file or digest")
        name = st.text_input("Set name (new versions)")
        by = st.text_input("Approver")
        products = st.text_input("Products (comma separated)", value="TERM")
        bases = st.text_input("Bases (comma separated)", value="be")
        start = st.date_input("First valuation date", value=date(2025, 1, 1))
        supersedes = st.text_input("Supersedes (decision ID, optional)")
        if st.form_submit_button("Approve"):
            try:
                decision = api.approve_assumption_set(
                    target,
                    by=by,
                    products=[p.strip() for p in products.split(",") if p.strip()],
                    bases=[b.strip() for b in bases.split(",") if b.strip()],
                    effective_from=start,
                    name=name or None,
                    supersedes=supersedes or None,
                    register=register,
                )
                st.success(f"{decision.decision_id}: approved {decision.version}")
            except api.AvkError as error:
                st.error(f"{type(error).__name__}: {error}")
    with st.form("revoke"):
        st.write("Revoke an approval")
        decision_id = st.text_input("Decision ID")
        by = st.text_input("Revoked by")
        reason = st.text_input("Reason")
        if st.form_submit_button("Revoke"):
            try:
                revoked = api.revoke_approval(decision_id, by=by, reason=reason, register=register)
                st.success(f"{revoked.decision_id}: revoked {revoked.revokes}")
            except api.AvkError as error:
                st.error(f"{type(error).__name__}: {error}")
