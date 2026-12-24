/**
 * Google Apps Script: starter GitHub-jobben med en gang det kommer FINN-e-post.
 * Oppsett: se README.md. Tokenet ligger i Script Properties som GITHUB_TOKEN, aldri her.
 */
const REPO = "erlendhalvorsen-ai/skipriser";
const ETIKETT = "FINN";

function sjekk() {
  const lager = PropertiesService.getScriptProperties();
  const traader = GmailApp.search("label:" + ETIKETT + " newer_than:2d", 0, 20);
  let nyeste = 0;
  traader.forEach(t => { nyeste = Math.max(nyeste, t.getLastMessageDate().getTime()); });
  if (nyeste <= Number(lager.getProperty("SIST") || 0)) return;

  const svar = UrlFetchApp.fetch(
    "https://api.github.com/repos/" + REPO + "/actions/workflows/macbook-kupp.yml/dispatches", {
      method: "post",
      contentType: "application/json",
      headers: { Authorization: "Bearer " + lager.getProperty("GITHUB_TOKEN"), Accept: "application/vnd.github+json" },
      payload: JSON.stringify({ ref: "main" }),
      muteHttpExceptions: true,
    });
  const kode = svar.getResponseCode();
  if (kode < 200 || kode > 299) throw new Error("GitHub svarte " + kode);  // prøves igjen neste gang
  lager.setProperty("SIST", String(nyeste));
}
