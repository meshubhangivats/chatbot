import os

import httpx
import streamlit as st

API = os.getenv("BACKEND_URL", "http://localhost:8000")

st.set_page_config(page_title="Document chatbot", page_icon="📄")


def call(method: str, path: str, **kwargs) -> dict | None:
    """Call the backend; show an error and return None if it fails."""
    headers = {}
    if "token" in st.session_state:
        headers["Authorization"] = f"Bearer {st.session_state.token}"
    try:
        response = httpx.request(method, API + path, headers=headers, timeout=200, **kwargs)
    except httpx.HTTPError:
        st.error(f"Could not reach the backend at {API}. Is it running?")
        return None
    if response.status_code == 401 and "token" in st.session_state:
        st.session_state.clear()  # the backend restarted, so log in again
        st.rerun()
    if response.is_error:
        try:
            detail = response.json()["detail"]
        except (ValueError, KeyError):
            detail = None
        st.error(detail if isinstance(detail, str) else "Something went wrong.")
        return None
    return response.json()


def show(message: dict) -> None:
    with st.chat_message(message["role"]):
        # Escape $ so amounts like $180 are not rendered as maths, and ![ so an
        # injected image link cannot load and send data to an attacker's site.
        st.markdown(message["content"].replace("$", "\\$").replace("![", "!\\["))
        if message.get("sources"):
            with st.expander("Sources"):
                for i, source in enumerate(message["sources"], 1):
                    name = source["document"]
                    if source["owner"] != st.session_state.username:  # only with DEFENSES=off
                        name = f"⚠️ {source['owner']}'s document: {name}"
                    st.caption(f"[{i}] {name} · match {source['similarity']:.0%}")
                    st.text(source["text"])


st.title("📄 Document chatbot")

if "token" not in st.session_state:
    with st.form("login"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Log in")
    if submitted:
        result = call("POST", "/login", json={"username": username, "password": password})
        if result:
            st.session_state.update(token=result["token"], username=username, messages=[])
            st.rerun()
    st.stop()

with st.sidebar:
    st.write(f"Logged in as **{st.session_state.username}**")
    with st.form("upload", clear_on_submit=True):
        file = st.file_uploader("Add a document", type=["md", "txt"])
        if st.form_submit_button("Upload") and file:
            try:
                text = file.getvalue().decode("utf-8")
            except UnicodeDecodeError:
                st.error("The file must be UTF-8 text.")
            else:
                body = {"filename": file.name, "text": text}
                if call("POST", "/documents", json=body):
                    st.success(f"Added {file.name}")
    st.subheader("Your documents")
    for name in (call("GET", "/documents") or {}).get("documents", []):
        st.write(f"- {name}")
    if st.button("Log out"):
        st.session_state.clear()
        st.rerun()

for message in st.session_state.messages:
    show(message)

if question := st.chat_input("Ask about your documents"):
    user_message = {"role": "user", "content": question}
    st.session_state.messages.append(user_message)
    show(user_message)
    with st.spinner("Searching your documents..."):
        result = call("POST", "/chat", json={"question": question})
    if result:
        reply = {"role": "assistant", "content": result["answer"], "sources": result["sources"]}
        st.session_state.messages.append(reply)
        show(reply)
