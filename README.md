# Trackr spring week alerts

Checks https://app.the-trackr.com/uk-finance/spring-weeks every 30 minutes on GitHub Actions and emails you when a programme newly opens.

## Secrets needed
Settings > Secrets and variables > Actions:

| Name | Value |
|---|---|
| `SMTP_HOST` | `smtp.gmail.com` |
| `SMTP_PORT` | `465` |
| `SMTP_USER` | Gmail address that sends the alerts |
| `SMTP_PASS` | 16-character Gmail app password (https://myaccount.google.com/apppasswords) |
| `EMAIL_TO` | Outlook address that receives them |

Also set Settings > Actions > General > Workflow permissions to **Read and write**.

## Notes
- Run it manually from the Actions tab with **Run workflow**. The first run emails a list of everything currently open.
- GitHub sometimes runs scheduled jobs 5 to 15 minutes late.
- If Trackr changes its page and scraping breaks, the run fails and GitHub emails you.
- To stop it: Actions tab > workflow > ... > Disable workflow.
