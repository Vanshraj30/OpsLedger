# Before submission

1. Extract the ZIP, open the folder in VS Code.
2. Open a terminal in the folder; run `python -m venv .venv`. On Windows, run `.venv\Scripts\Activate.ps1`.
3. Run `python -m pip install -r requirements.txt`.
4. Copy `.env.example` to `.env`. Put your Gemini key in that private file (never share or commit it).
5. Run `python -m uvicorn app.main:app --reload`, then open http://127.0.0.1:8000.
6. Run `python -m tests.eval_runner --json eval_results.json` in another terminal.
7. Inspect the two initial failures in `eval_initial.json`; personally write the README post-mortem.
8. Push to public GitHub and deploy on Render. Add the Gemini key as a secret there. Verify the public URL and add it to README.
9. Submit both URLs in the AntBox form while signed in with your KIIT email, before 12:00 PM IST on 31 December 2026.

## Interview learning order
Begin with policies and db.py, then rules.py, retrieval.py, models.py, llm.py, agent.py, tools.py, main.py, and finally the browser UI. Walk through one ordinary refund, one permanent failure, and one attack; explain why the database unique constraints and revalidated approval are both required.
