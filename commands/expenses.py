import discord
from discord import ui
from discord.ext import commands
import datetime
import re
import data_manager
import i18n

EXP_I18N = {
    "en": {
        "cat_hotel": "Hotel / Accommodation",
        "cat_car": "Travel / Fuel",
        "cat_fee": "Tournament / Entry Fee",
        "cat_other": "Other",
        "pub_items_field": "💰 Recorded Tournament Expenses",
        "pub_paid_by": "paid by {payer}, {count} pers.",
        "pub_onsite_tag": "Pay on-site individually",
        "pub_net_field": "⚖️ Open Cost Settlements (Netted)",
        "pub_all_settled": "✅ *All upfront expenses are completely settled!*",
        "eph_title": "💰 Expenses & Split: {title}",
        "eph_footer": "Tournament ID: {cid} • Netting active (on-site items remain separate)",
        "eph_empty": "No expenses recorded for this tournament yet.\n\nClick **➕ Add Expense** to log hotel, fuel, or entry fees (either **paid upfront** for Splitwise-style netting or **pay on-site** as booking info).",
        "eph_my_title": "👤 Your Personal Balance",
        "eph_my_pay": "🔴 You owe **{name}**: **`{amt}`**",
        "eph_my_get": "🟢 **{name}** owes you: **`{amt}`**",
        "eph_my_onsite": "🏨 Still to pay on-site (**{title}**): **`{amt}`**",
        "eph_my_clear": "✅ *You currently have no open payments!*",
        "eph_net_title": "⚖️ All Open Net Settlements",
        "eph_items_title": "🧾 Recorded Items",
        "eph_shares_lbl": "Shares",
        "eph_onsite_short": "On-site",
        "eph_settled_title": "💸 Confirmed Payments",
        "btn_add": "Add Expense",
        "btn_settle": "Mark Payment",
        "btn_delete": "Delete / Undo",
        "err_only_part": "⛔ Only committed tournament participants or the Orga team can record expenses.",
        "err_no_parts": "❌ There are no committed participants for this tournament yet.",
        "setup_prompt": "➕ **Configure New Expense:**\nSelect category, payment type (*Paid upfront* vs. *Pay on-site*), and affected participants:",
        "ph_cat": "1. Select category...",
        "ph_mode": "2. Select payment mode...",
        "mode_split_lbl": "Paid upfront (netted across participants)",
        "mode_split_desc": "Debts are split and netted automatically",
        "mode_onsite_lbl": "Pay on-site individually (booking info only)",
        "mode_onsite_desc": "Everyone pays their own share on-site (no debt netting)",
        "all_committed": "ALL Committed ({count} players)",
        "all_committed_desc": "Splits the amount across all committed participants",
        "ph_ben": "3. Select affected participants (multi-select)...",
        "me_payer": "Me ({name})",
        "ph_payer": "4. Who paid / fronted the money?",
        "btn_next_modal": "Next: Enter Amount & Title",
        "err_pick_ben": "⚠️ Please select at least one participant (or *ALL Committed*) in Step 3.",
        "modal_title_split": "Record Upfront Expense",
        "modal_title_onsite": "Record On-Site Cost",
        "modal_lbl_title": "Title / Purpose",
        "modal_ph_title": "e.g. Hotel Double 1, Fuel Car 1, Team Fee...",
        "modal_lbl_amt": "Amount in {curr} (e.g. {example})",
        "modal_lbl_calc": "Calculation: 'total' or 'per_person'",
        "err_invalid_amt": "❌ Invalid amount! Please enter a positive number (e.g. `{example}`).",
        "saved_msg": "✅ Expense **{title}** (`{amt}`) saved for {count} participant(s)! *(📩 {dms} notified via DM)*",
        "dm_onsite_title": "🏨 New On-Site Cost: {event}",
        "dm_onsite_desc": "A new cost item to be **paid on-site individually** was added for **{event}**:\n\n• **Item:** {emoji} {title} ({cat})\n• **Your share (on-site):** **`{amt}`**{jump}",
        "dm_split_title": "💰 New Tournament Expense: {event}",
        "dm_split_desc": "A new expense was recorded for **{event}**:\n\n• **Item:** {emoji} {title} ({cat})\n• **Paid by:** **{payer}**\n• **Your share:** **`{amt}`** *(Total: {total})*\n\n💡 *Click **\"💰 Expenses & Split\"** under the tournament message to view your netted balance and mark payments as settled.*{jump}",
        "jump_tournament": "\n\n🔗 [Jump to Tournament]({url})",
        "no_open_settle": "✅ There are currently no open payments or on-site items for you to mark.",
        "settle_prompt": "💸 **Confirm payment or toggle on-site status:**",
        "ph_settle": "Select a payment to confirm / toggle...",
        "settle_paid_to": "Paid to {name}: {amt}",
        "settle_paid_desc": "Marks your open balance as paid/transferred",
        "settle_recv_from": "Received from {name}: {amt}",
        "settle_recv_desc": "Confirms receipt of payment",
        "settle_orga": "[Orga] {frm} -> {to}: {amt}",
        "settle_onsite_open": "reopen as UNPAID",
        "settle_onsite_paid": "mark as PAID ON-SITE",
        "settle_done": "✅ Payment **{frm} ➔ {to}** (`{amt}`) recorded as settled!",
        "dm_settled_title": "💸 Payment Marked as Settled: {event}",
        "dm_settled_desc": "**{actor}** marked the balance of **`{amt}`** (**{frm}** ➔ **{to}**) in **{event}** as **paid**.",
        "onsite_toggled_paid": "✅ On-site share marked as **paid on-site**!",
        "onsite_toggled_open": "🏨 On-site share set back to **open**.",
        "no_deletable": "❌ No entries found that you are allowed to delete.",
        "del_prompt": "🗑️ **Delete expense item or undo payment confirmation:**",
        "ph_delete": "Select item to delete or payment to undo...",
        "del_exp_lbl": "Item #{id}: {title} ({amt})",
        "del_set_lbl": "Undo payment: {frm} -> {to} ({amt})",
        "del_exp_done": "🗑️ Expense item `#{id}` deleted.",
        "del_set_done": "↩️ Payment confirmation undone."
    },
    "de": {
        "cat_hotel": "Hotel / Unterkunft",
        "cat_car": "Fahrt / Sprit",
        "cat_fee": "Turnier / Startgeld",
        "cat_other": "Sonstiges",
        "pub_items_field": "💰 Eingetragene Turnierkosten",
        "pub_paid_by": "ausgelegt von {payer}, {count} Pers.",
        "pub_onsite_tag": "Vor Ort selbst zahlen",
        "pub_net_field": "⚖️ Offener Kosten-Ausgleich (Verrechnet)",
        "pub_all_settled": "✅ *Alle ausgelegten Kosten sind vollständig ausgeglichen!*",
        "eph_title": "💰 Kosten & Split: {title}",
        "eph_footer": "Turnier-ID: {cid} • Verrechnung aktiv (Vor-Ort-Posten bleiben separat)",
        "eph_empty": "Noch keine Ausgaben für dieses Turnier eingetragen.\n\nÜber **➕ Ausgabe eintragen** kannst du Hotel-, Fahrt- oder Turnierkosten hinzufügen (entweder bereits **ausgelegt** zur Verrechnung oder als **Vor-Ort-Selbstzahlung**).",
        "eph_my_title": "👤 Deine persönliche Übersicht",
        "eph_my_pay": "🔴 Du zahlst an **{name}**: **`{amt}`**",
        "eph_my_get": "🟢 Du bekommst von **{name}**: **`{amt}`**",
        "eph_my_onsite": "🏨 Vor Ort noch selbst zu zahlen (**{title}**): **`{amt}`**",
        "eph_my_clear": "✅ *Für dich sind aktuell keine Zahlungen offen!*",
        "eph_net_title": "⚖️ Offene Ausgleichszahlungen (Gesamt, verrechnet)",
        "eph_items_title": "🧾 Erfasste Posten",
        "eph_shares_lbl": "Anteile",
        "eph_onsite_short": "Vor Ort",
        "eph_settled_title": "💸 Bestätigte Zahlungen",
        "btn_add": "Ausgabe eintragen",
        "btn_settle": "Zahlung markieren",
        "btn_delete": "Löschen / Rückgängig",
        "err_only_part": "⛔ Nur zugesagte Turnier-Teilnehmer oder das Orgateam können Ausgaben eintragen.",
        "err_no_parts": "❌ Es gibt aktuell noch keine Zusagen für dieses Turnier.",
        "setup_prompt": "➕ **Neue Ausgabe konfigurieren:**\nWähle Kategorie, Zahlungsart (*Ausgelegt* vs. *Vor Ort selbst zahlen*) und die betroffenen Spieler:",
        "ph_cat": "1. Kategorie wählen...",
        "ph_mode": "2. Zahlungsart wählen...",
        "mode_split_lbl": "Bereits ausgelegt (wird mit Teilnehmern verrechnet)",
        "mode_split_desc": "Schulden werden im Splitwise-Saldo aufgeteilt & verrechnet",
        "mode_onsite_lbl": "Vor Ort selbst zu zahlen (nur Buchungs-Info)",
        "mode_onsite_desc": "Jeder zahlt seinen Anteil vor Ort selbst (keine Verrechnung)",
        "all_committed": "ALLE Zugesagten ({count} Personen)",
        "all_committed_desc": "Teilt den Betrag auf alle zugesagten Spieler auf",
        "ph_ben": "3. Betroffene Teilnehmer auswählen (Mehrfachauswahl)...",
        "me_payer": "Ich ({name})",
        "ph_payer": "4. Wer hat bezahlt / ausgelegt?",
        "btn_next_modal": "Weiter: Betrag & Titel eingeben",
        "err_pick_ben": "⚠️ Bitte wähle in Schritt 3 mindestens einen Teilnehmer (oder *ALLE Zugesagten*) aus.",
        "modal_title_split": "Ausgelegte Kosten eintragen",
        "modal_title_onsite": "Vor-Ort-Kosten eintragen",
        "modal_lbl_title": "Bezeichnung / Zweck",
        "modal_ph_title": "z.B. Hotel DZ 1, Sprit Auto 1, Startgeld...",
        "modal_lbl_amt": "Betrag in {curr} (z.B. {example})",
        "modal_lbl_calc": "Berechnung: 'gesamt' oder 'pro_person'",
        "err_invalid_amt": "❌ Ungültiger Betrag! Bitte eine positive Zahl eingeben (z.B. `{example}`).",
        "saved_msg": "✅ Ausgabe **{title}** (`{amt}`) für {count} Teilnehmer gespeichert! *(📩 {dms} per DM benachrichtigt)*",
        "dm_onsite_title": "🏨 Neue Vor-Ort-Kosten: {event}",
        "dm_onsite_desc": "Für das Turnier **{event}** wurde ein neuer Kostenpunkt eingetragen, der **vor Ort selbst bezahlt** wird:\n\n• **Posten:** {emoji} {title} ({cat})\n• **Dein Anteil (vor Ort):** **`{amt}`**{jump}",
        "dm_split_title": "💰 Neue Turnier-Ausgabe: {event}",
        "dm_split_desc": "Für das Turnier **{event}** wurde eine neue Ausgabe eingetragen:\n\n• **Posten:** {emoji} {title} ({cat})\n• **Ausgelegt von:** **{payer}**\n• **Dein Anteil:** **`{amt}`** *(Gesamt: {total})*\n\n💡 *Klicke unter dem Turnier auf **„💰 Kosten & Split“**, um deinen verrechneten Netto-Betrag zu sehen und Zahlungen als erledigt zu markieren.*{jump}",
        "jump_tournament": "\n\n🔗 [Zum Turnier im Discord]({url})",
        "no_open_settle": "✅ Für dich gibt es aktuell keine offenen Zahlungen oder Vor-Ort-Posten zum Abhaken.",
        "settle_prompt": "💸 **Zahlung bestätigen oder Vor-Ort-Status umschalten:**",
        "ph_settle": "Wähle eine Zahlung zum Bestätigen / Umschalten...",
        "settle_paid_to": "Gezahlt an {name}: {amt}",
        "settle_paid_desc": "Markiert deinen offenen Saldo als überwiesen/bezahlt",
        "settle_recv_from": "Erhalten von {name}: {amt}",
        "settle_recv_desc": "Bestätigt den Zahlungseingang",
        "settle_orga": "[Orga] {frm} -> {to}: {amt}",
        "settle_onsite_open": "wieder auf OFFEN setzen",
        "settle_onsite_paid": "als VOR ORT BEZAHLT markieren",
        "settle_done": "✅ Zahlung **{frm} ➔ {to}** (`{amt}`) als erledigt verbucht!",
        "dm_settled_title": "💸 Zahlung markiert: {event}",
        "dm_settled_desc": "**{actor}** hat den Ausgleich über **`{amt}`** (**{frm}** ➔ **{to}**) im Turnier **{event}** als **bezahlt** markiert.",
        "onsite_toggled_paid": "✅ Vor-Ort-Anteil wurde als **vor Ort bezahlt** markiert!",
        "onsite_toggled_open": "🏨 Vor-Ort-Anteil wurde wieder auf **offen** gesetzt.",
        "no_deletable": "❌ Keine eigenen Einträge gefunden (oder keine Orga-Rechte).",
        "del_prompt": "🗑️ **Eintrag löschen oder Zahlung rückgängig machen:**",
        "ph_delete": "Posten löschen oder Zahlung rückgängig machen...",
        "del_exp_lbl": "Posten #{id}: {title} ({amt})",
        "del_set_lbl": "Zahlung rückgängig: {frm} -> {to} ({amt})",
        "del_exp_done": "🗑️ Kosten-Posten `#{id}` wurde gelöscht.",
        "del_set_done": "↩️ Zahlungsbestätigung wurde rückgängig gemacht."
    },
    "cs": {
        "cat_hotel": "Hotel / Ubytování",
        "cat_car": "Cesta / Palivo",
        "cat_fee": "Turnaj / Startovné",
        "cat_other": "Ostatní",
        "pub_items_field": "💰 Zadané náklady turnaje",
        "pub_paid_by": "zaplatil/a {payer}, {count} os.",
        "pub_onsite_tag": "Platba individuálně na místě",
        "pub_net_field": "⚖️ Nevyrovnané vyúčtování (Započteno)",
        "pub_all_settled": "✅ *Všechny zaplacené náklady jsou plně vyrovnány!*",
        "eph_title": "💰 Náklady a rozúčtování: {title}",
        "eph_footer": "ID turnaje: {cid} • Započtení aktivní (platby na místě zůstávají oddělené)",
        "eph_empty": "Pro tento turnaj zatím nebyly zadány žádné výdaje.\n\nKlikni na **➕ Přidat výdaj** pro přidání hotelu, paliva či startovného.",
        "eph_my_title": "👤 Tvůj osobní přehled",
        "eph_my_pay": "🔴 Platíš uživateli **{name}**: **`{amt}`**",
        "eph_my_get": "🟢 Dostaneš od **{name}**: **`{amt}`**",
        "eph_my_onsite": "🏨 Zaplatit na místě (**{title}**): **`{amt}`**",
        "eph_my_clear": "✅ *Aktuálně nemáš žádné nevyrovnané platby!*",
        "eph_net_title": "⚖️ Všechny otevřené platby (Celkem)",
        "eph_items_title": "🧾 Zadané položky",
        "eph_shares_lbl": "Podíly",
        "eph_onsite_short": "Na místě",
        "eph_settled_title": "💸 Potvrzené platby",
        "btn_add": "Přidat výdaj",
        "btn_settle": "Označit platbu",
        "btn_delete": "Smazat / Vrátit",
        "err_only_part": "⛔ Výdaje mohou zadávat pouze přihlášení účastníci nebo Orga tým.",
        "err_no_parts": "❌ Na tento turnaj zatím nejsou žádní přihlášení účastníci.",
        "setup_prompt": "➕ **Nastavení nového výdaje:**\nVyber kategorii, způsob platby a dotčené účastníky:",
        "ph_cat": "1. Vyber kategorii...",
        "ph_mode": "2. Vyber způsob platby...",
        "mode_split_lbl": "Zaplaceno předem (rozpočítá se mezi účastníky)",
        "mode_split_desc": "Dluhy se automaticky započítají",
        "mode_onsite_lbl": "Platba na místě (pouze info o rezervaci)",
        "mode_onsite_desc": "Každý si platí svůj podíl na místě",
        "all_committed": "VŠICHNI přihlášení ({count} osob)",
        "all_committed_desc": "Rozdělí částku mezi všechny přihlášené hráče",
        "ph_ben": "3. Vyber dotčené účastníky...",
        "me_payer": "Já ({name})",
        "ph_payer": "4. Kdo platil?",
        "btn_next_modal": "Pokračovat: Zadat částku a název",
        "err_pick_ben": "⚠️ Vyber prosím v kroku 3 alespoň jednoho účastníka.",
        "modal_title_split": "Zadat zaplacený výdaj",
        "modal_title_onsite": "Zadat platbu na místě",
        "modal_lbl_title": "Název / Účel",
        "modal_ph_title": "např. Hotel pokoj 1, Palivo Auto 1, Startovné...",
        "modal_lbl_amt": "Částka v {curr} (např. {example})",
        "modal_lbl_calc": "Výpočet: 'total' nebo 'per_person'",
        "err_invalid_amt": "❌ Neplatná částka! Zadej kladné číslo (např. `{example}`).",
        "saved_msg": "✅ Výdaj **{title}** (`{amt}`) uložen pro {count} účastníků! *(📩 {dms} upozorněno do SZ)*",
        "dm_onsite_title": "🏨 Nová platba na místě: {event}",
        "dm_onsite_desc": "Pro turnaj **{event}** byla přidána položka k **úhradě na místě**:\n\n• **Položka:** {emoji} {title} ({cat})\n• **Tvůj podíl (na místě):** **`{amt}`**{jump}",
        "dm_split_title": "💰 Nový výdaj turnaje: {event}",
        "dm_split_desc": "Pro turnaj **{event}** byl zadán nový výdaj:\n\n• **Položka:** {emoji} {title} ({cat})\n• **Zaplatil/a:** **{payer}**\n• **Tvůj podíl:** **`{amt}`** *(Celkem: {total})*{jump}",
        "jump_tournament": "\n\n🔗 [Přejít na turnaj]({url})",
        "no_open_settle": "✅ Nemáš žádné otevřené platby k potvrzení.",
        "settle_prompt": "💸 **Potvrdit platbu nebo přepnout stav platby na místě:**",
        "ph_settle": "Vyber platbu...",
        "settle_paid_to": "Zaplaceno uživateli {name}: {amt}",
        "settle_paid_desc": "Označí tvůj dluh jako uhrazený",
        "settle_recv_from": "Přijato od {name}: {amt}",
        "settle_recv_desc": "Potvrdí přijetí platby",
        "settle_orga": "[Orga] {frm} -> {to}: {amt}",
        "settle_onsite_open": "vrátit na NEZAPLACENO",
        "settle_onsite_paid": "označit jako ZAPLACENO NA MÍSTĚ",
        "settle_done": "✅ Platba **{frm} ➔ {to}** (`{amt}`) označena jako vyrovnaná!",
        "dm_settled_title": "💸 Platba potvrzena: {event}",
        "dm_settled_desc": "**{actor}** označil/a vyrovnání **`{amt}`** (**{frm}** ➔ **{to}**) v turnaji **{event}** jako **uhrazené**.",
        "onsite_toggled_paid": "✅ Podíl označen jako **zaplacený na místě**!",
        "onsite_toggled_open": "🏨 Podíl vrácen na **otevřený**.",
        "no_deletable": "❌ Žádné položky ke smazání.",
        "del_prompt": "🗑️ **Smazat položku nebo zrušit potvrzení platby:**",
        "ph_delete": "Vyber položku ke smazání...",
        "del_exp_lbl": "Položka #{id}: {title} ({amt})",
        "del_set_lbl": "Zrušit platbu: {frm} -> {to} ({amt})",
        "del_exp_done": "🗑️ Položka `#{id}` byla smazána.",
        "del_set_done": "↩️ Potvrzení platby bylo zrušeno."
    },
    "it": {
        "cat_hotel": "Hotel / Alloggio",
        "cat_car": "Viaggio / Carburante",
        "cat_fee": "Torneo / Iscrizione",
        "cat_other": "Altro",
        "pub_items_field": "💰 Spese Torneo Registrate",
        "pub_paid_by": "anticipato da {payer}, {count} pers.",
        "pub_onsite_tag": "Pagamento individuale in loco",
        "pub_net_field": "⚖️ Conguaglio Spese Aperto (Netto)",
        "pub_all_settled": "✅ *Tutte le spese anticipate sono state saldate!*",
        "eph_title": "💰 Spese e Split: {title}",
        "eph_footer": "ID Torneo: {cid} • Compensazione attiva (voci in loco separate)",
        "eph_empty": "Nessuna spesa registrata per questo torneo.\n\nClicca su **➕ Aggiungi Spesa** per inserire costi di hotel, viaggio o iscrizione.",
        "eph_my_title": "👤 Il Tuo Bilancio Personale",
        "eph_my_pay": "🔴 Devi dare a **{name}**: **`{amt}`**",
        "eph_my_get": "🟢 Ricevi da **{name}**: **`{amt}`**",
        "eph_my_onsite": "🏨 Da pagare in loco (**{title}**): **`{amt}`**",
        "eph_my_clear": "✅ *Non hai pagamenti in sospeso!*",
        "eph_net_title": "⚖️ Tutti i Conguagli Aperti",
        "eph_items_title": "🧾 Voci Registrate",
        "eph_shares_lbl": "Quote",
        "eph_onsite_short": "In loco",
        "eph_settled_title": "💸 Pagamenti Confermati",
        "btn_add": "Aggiungi Spesa",
        "btn_settle": "Segna Pagamento",
        "btn_delete": "Elimina / Annulla",
        "err_only_part": "⛔ Solo gli iscritti al torneo o il team Orga possono inserire spese.",
        "err_no_parts": "❌ Non ci sono ancora iscritti confermati per questo torneo.",
        "setup_prompt": "➕ **Configura Nuova Spesa:**\nScegli categoria, modalità di pagamento e partecipanti coinvolti:",
        "ph_cat": "1. Scegli categoria...",
        "ph_mode": "2. Scegli modalità...",
        "mode_split_lbl": "Anticipato (diviso e compensato tra i partecipanti)",
        "mode_split_desc": "I debiti vengono compensati automaticamente",
        "mode_onsite_lbl": "Da pagare in loco (solo info prenotazione)",
        "mode_onsite_desc": "Ognuno paga la propria quota sul posto",
        "all_committed": "TUTTI gli iscritti ({count} persone)",
        "all_committed_desc": "Divide l'importo tra tutti i partecipanti confermati",
        "ph_ben": "3. Seleziona partecipanti coinvolti...",
        "me_payer": "Io ({name})",
        "ph_payer": "4. Chi ha anticipato / pagato?",
        "btn_next_modal": "Avanti: Inserisci Importo e Titolo",
        "err_pick_ben": "⚠️ Seleziona almeno un partecipante al Passo 3.",
        "modal_title_split": "Registra Spesa Anticipata",
        "modal_title_onsite": "Registra Costo in Loco",
        "modal_lbl_title": "Titolo / Causale",
        "modal_ph_title": "es. Hotel Doppia 1, Benzina Auto 1, Iscrizione...",
        "modal_lbl_amt": "Importo in {curr} (es. {example})",
        "modal_lbl_calc": "Calcolo: 'total' o 'per_person'",
        "err_invalid_amt": "❌ Importo non valido! Inserisci un numero positivo (es. `{example}`).",
        "saved_msg": "✅ Spesa **{title}** (`{amt}`) salvata per {count} partecipanti! *(📩 {dms} notificati via DM)*",
        "dm_onsite_title": "🏨 Nuovo Costo in Loco: {event}",
        "dm_onsite_desc": "È stata aggiunta una spesa **da saldare in loco** per **{event}**:\n\n• **Voce:** {emoji} {title} ({cat})\n• **La tua quota (in loco):** **`{amt}`**{jump}",
        "dm_split_title": "💰 Nuova Spesa Torneo: {event}",
        "dm_split_desc": "È stata registrata una nuova spesa per **{event}**:\n\n• **Voce:** {emoji} {title} ({cat})\n• **Anticipata da:** **{payer}**\n• **La tua quota:** **`{amt}`** *(Totale: {total})*{jump}",
        "jump_tournament": "\n\n🔗 [Vai al Torneo]({url})",
        "no_open_settle": "✅ Non ci sono pagamenti aperti da confermare per te.",
        "settle_prompt": "💸 **Conferma pagamento o cambia stato in loco:**",
        "ph_settle": "Seleziona un pagamento...",
        "settle_paid_to": "Pagato a {name}: {amt}",
        "settle_paid_desc": "Segna il tuo saldo come pagato",
        "settle_recv_from": "Ricevuto da {name}: {amt}",
        "settle_recv_desc": "Conferma la ricezione del pagamento",
        "settle_orga": "[Orga] {frm} -> {to}: {amt}",
        "settle_onsite_open": "riapri come DA PAGARE",
        "settle_onsite_paid": "segna come PAGATO IN LOCO",
        "settle_done": "✅ Pagamento **{frm} ➔ {to}** (`{amt}`) registrato!",
        "dm_settled_title": "💸 Pagamento Segnato: {event}",
        "dm_settled_desc": "**{actor}** ha segnato il saldo di **`{amt}`** (**{frm}** ➔ **{to}**) per **{event}** come **pagato**.",
        "onsite_toggled_paid": "✅ Quota segnata come **pagata in loco**!",
        "onsite_toggled_open": "🏨 Quota riportata su **da pagare**.",
        "no_deletable": "❌ Nessuna voce eliminabile trovata.",
        "del_prompt": "🗑️ **Elimina spesa o annulla conferma pagamento:**",
        "ph_delete": "Seleziona voce...",
        "del_exp_lbl": "Voce #{id}: {title} ({amt})",
        "del_set_lbl": "Annulla pagamento: {frm} -> {to} ({amt})",
        "del_exp_done": "🗑️ Voce `#{id}` eliminata.",
        "del_set_done": "↩️ Conferma di pagamento annullata."
    },
    "ja": {
        "cat_hotel": "ホテル・宿泊費",
        "cat_car": "交通費・ガソリン代",
        "cat_fee": "大会参加費・エントリー費",
        "cat_other": "その他",
        "pub_items_field": "💰 登録済みの遠征・大会費用",
        "pub_paid_by": "{payer} 立替・{count}名",
        "pub_onsite_tag": "現地個別払い",
        "pub_net_field": "⚖️ 未精算の立替残高（相殺済み）",
        "pub_all_settled": "✅ *すべての立替費用が精算済みです！*",
        "eph_title": "💰 費用＆割り勘精算: {title}",
        "eph_footer": "大会ID: {cid} • 自動相殺有効（現地払い項目は別枠）",
        "eph_empty": "この大会の費用はまだ登録されていません。\n\n**➕ 費用を追加** からホテル代・交通費・参加費（**立替精算** または **現地個別払い**）を登録できます。",
        "eph_my_title": "👤 あなたの精算状況",
        "eph_my_pay": "🔴 **{name}** さんへ支払い: **`{amt}`**",
        "eph_my_get": "🟢 **{name}** さんから受取: **`{amt}`**",
        "eph_my_onsite": "🏨 現地で個別払い（**{title}**）: **`{amt}`**",
        "eph_my_clear": "✅ *現在、未払いの精算はありません！*",
        "eph_net_title": "⚖️ 全体の未精算リスト（相殺後）",
        "eph_items_title": "🧾 登録された費用項目",
        "eph_shares_lbl": "内訳",
        "eph_onsite_short": "現地払い",
        "eph_settled_title": "💸 精算完了済みの履歴",
        "btn_add": "費用を追加",
        "btn_settle": "支払いを記録",
        "btn_delete": "削除 / 取消",
        "err_only_part": "⛔ 大会の参加確定メンバーまたは運営チームのみ費用を登録できます。",
        "err_no_parts": "❌ この大会にはまだ参加確定メンバーがいません。",
        "setup_prompt": "➕ **新規費用の設定:**\nカテゴリー、支払方法（*立替精算* または *現地個別払い*）、対象メンバーを選択してください:",
        "ph_cat": "1. カテゴリーを選択...",
        "ph_mode": "2. 支払方法を選択...",
        "mode_split_lbl": "立替払い済み（参加者間で自動相殺・割り勘）",
        "mode_split_desc": "立替分を自動で相殺計算します",
        "mode_onsite_lbl": "現地で各自払い（予約金額の共有のみ）",
        "mode_onsite_desc": "現地で各自が支払います（立替精算には含めません）",
        "all_committed": "参加者全員（{count}名）",
        "all_committed_desc": "参加確定メンバー全員で均等に割ります",
        "ph_ben": "3. 対象メンバーを選択（複数選択可）...",
        "me_payer": "自分（{name}）",
        "ph_payer": "4. 誰が立て替えましたか？",
        "btn_next_modal": "次へ: 金額と項目名を入力",
        "err_pick_ben": "⚠️ ステップ3で対象メンバー（または参加者全員）を選択してください。",
        "modal_title_split": "立替費用の登録",
        "modal_title_onsite": "現地払い費用の登録",
        "modal_lbl_title": "項目名 / 用途",
        "modal_ph_title": "例: ホテル ツイン1、車1ガソリン代、エントリー費...",
        "modal_lbl_amt": "金額 ({curr}) (例: {example})",
        "modal_lbl_calc": "計算方式: 'total' (合計) または 'per_person' (1人あたり)",
        "err_invalid_amt": "❌ 無効な金額です！正の数値を入力してください（例: `{example}`）。",
        "saved_msg": "✅ **{title}**（`{amt}`）を {count} 名分で保存しました！ *(📩 {dms} 名にDM通知済み)*",
        "dm_onsite_title": "🏨 新規現地払い費用: {event}",
        "dm_onsite_desc": "**{event}** に**現地で各自支払い**となる費用が登録されました:\n\n• **項目:** {emoji} {title} ({cat})\n• **あなたの支払額（現地）:** **`{amt}`**{jump}",
        "dm_split_title": "💰 新規立替費用: {event}",
        "dm_split_desc": "**{event}** に新しい立替費用が登録されました:\n\n• **項目:** {emoji} {title} ({cat})\n• **立替者:** **{payer}**\n• **あなたの負担分:** **`{amt}`** *(合計: {total})*\n\n💡 *大会メッセージ下の **「💰 費用＆精算」** から相殺後の支払額の確認や精算完了マークが行えます。*{jump}",
        "jump_tournament": "\n\n🔗 [大会チャンネルへ移動]({url})",
        "no_open_settle": "✅ 現在、確認可能な未精算項目はありません。",
        "settle_prompt": "💸 **精算完了の確認または現地払い状態の切り替え:**",
        "ph_settle": "項目を選択...",
        "settle_paid_to": "{name} へ支払済: {amt}",
        "settle_paid_desc": "送金・支払完了としてマークします",
        "settle_recv_from": "{name} から受取済: {amt}",
        "settle_recv_desc": "受取完了を確認します",
        "settle_orga": "[運営] {frm} -> {to}: {amt}",
        "settle_onsite_open": "未払いに戻す",
        "settle_onsite_paid": "現地支払済みにする",
        "settle_done": "✅ **{frm} ➔ {to}**（`{amt}`）を精算済みとして記録しました！",
        "dm_settled_title": "💸 精算完了の記録: {event}",
        "dm_settled_desc": "**{actor}** さんが **{event}** の精算 **`{amt}`**（**{frm}** ➔ **{to}**）を**支払済み**としてマークしました。",
        "onsite_toggled_paid": "✅ 現地払い分を**支払済み**に更新しました！",
        "onsite_toggled_open": "🏨 現地払い分を**未払い**に戻しました。",
        "no_deletable": "❌ 削除可能な項目がありません。",
        "del_prompt": "🗑️ **費用項目の削除または精算記録の取り消し:**",
        "ph_delete": "削除・取消する項目を選択...",
        "del_exp_lbl": "項目 #{id}: {title} ({amt})",
        "del_set_lbl": "精算取消: {frm} -> {to} ({amt})",
        "del_exp_done": "🗑️ 費用項目 `#{id}` を削除しました。",
        "del_set_done": "↩️ 精算完了記録を取り消しました。"
    }
}

CATEGORY_EMOJIS = {
    "hotel": "🏨",
    "car": "🚗",
    "fee": "🏆",
    "other": "🍕"
}


def et(lang: str, key: str, **kwargs) -> str:
    l_code = lang if lang in EXP_I18N else "en"
    tmpl = EXP_I18N[l_code].get(key) or EXP_I18N["en"].get(key, key)
    return tmpl.format(**kwargs) if kwargs else tmpl


def get_cat_info(lang: str, cat_key: str) -> tuple[str, str]:
    emoji = CATEGORY_EMOJIS.get(cat_key, "💰")
    label = et(lang, f"cat_{cat_key}") if f"cat_{cat_key}" in EXP_I18N["en"] else cat_key
    return emoji, label


def get_guild_currency_spec(guild_id) -> tuple[str, str, int, str]:
    s = data_manager.get_server_settings(guild_id)
    code = s.get("currency", "EUR")
    if code not in data_manager.SUPPORTED_CURRENCIES:
        code = "EUR"
    sym, dec, pos = data_manager.SUPPORTED_CURRENCIES[code]
    return code, sym, dec, pos


def fmt_money(guild_id, minor_units: int) -> str:
    code, sym, dec, pos = get_guild_currency_spec(guild_id)
    lang = i18n.get_guild_lang(guild_id)
    if dec == 0:
        num_str = f"{int(minor_units):,}"
    else:
        val = minor_units / (10 ** dec)
        num_str = f"{val:.{dec}f}"
        if lang in ("de", "cs", "it"):
            num_str = num_str.replace(".", ",")
    if pos == "before":
        return f"{sym}{num_str}"
    return f"{num_str} {sym}"


def parse_money_to_minor(guild_id, raw: str) -> int | None:
    _code, sym, dec, _pos = get_guild_currency_spec(guild_id)
    cleaned = raw
    for token in (sym, "€", "$", "£", "¥", "Kč", "CHF", "EUR", "USD", "CZK", "JPY", "GBP", " "):
        cleaned = cleaned.replace(token, "")
    cleaned = cleaned.strip().replace(",", ".")
    if dec == 0:
        if not re.match(r"^\d+$", cleaned):
            return None
        val = int(cleaned)
    else:
        if not re.match(rf"^\d+(\.\d{{1,{dec}}})?$", cleaned):
            return None
        val = round(float(cleaned) * (10 ** dec))
    return val if val > 0 else None


def is_orga_user(interaction: discord.Interaction) -> bool:
    if interaction.user.id in data_manager.DEVELOPER_IDS:
        return True
    if interaction.guild_id and isinstance(interaction.user, discord.Member):
        if interaction.user.guild_permissions.administrator:
            return True
        allowed = data_manager.get_allowed_roles(str(interaction.guild_id), "orgateam")
        if allowed and set(allowed) & {str(r.id) for r in interaction.user.roles}:
            return True
    return False


def get_clean_guest_name(raw_name: str) -> str:
    for prefix in ("Gast: ", "Guest: "):
        if raw_name.startswith(prefix):
            return raw_name[len(prefix):]
    return raw_name


def get_tourn_participants_list(guild_id, tourn_id: str) -> list[tuple[str, str]]:
    parts = data_manager.get_tournament_participants(guild_id, tourn_id)
    res = []
    seen = set()
    for disp_name, info in parts.items():
        if info.get("status") != "Zusagen":
            continue
        uid = str(info.get("user_id"))
        if uid in seen:
            continue
        seen.add(uid)
        res.append((uid, get_clean_guest_name(disp_name)))
    return res


def build_public_expense_fields(guild_id, tourn_id: str) -> list[tuple[str, str, bool]]:
    lang = i18n.get_guild_lang(guild_id)
    expenses, settlements = data_manager.get_tournament_expenses_full(guild_id, tourn_id)
    if not expenses and not settlements:
        return []

    transfers, _names, onsite_items = data_manager.calculate_tournament_net_debts(expenses, settlements)
    split_items = [e for e in expenses if e["payment_mode"] != "onsite"]
    fields = []

    posten_lines = []
    for e in split_items:
        emoji, _ = get_cat_info(lang, e["category"])
        count = len(e["shares"])
        paid_info = et(lang, "pub_paid_by", payer=e["payer_name"], count=count)
        posten_lines.append(
            f"{emoji} **{e['title']}** — `{fmt_money(guild_id, e['total_cents'])}` *({paid_info})*"
        )
    for e in onsite_items:
        emoji, _ = get_cat_info(lang, e["category"])
        statuses = [
            f"{'✅' if sh['onsite_paid'] else '🏨'} {sh['user_name']} (`{fmt_money(guild_id, sh['share_cents'])}`)"
            for sh in e["shares"]
        ]
        posten_lines.append(
            f"{emoji} **{e['title']}** *({et(lang, 'pub_onsite_tag')})*:\n    └ " + ", ".join(statuses)
        )

    if posten_lines:
        val = "\n".join(posten_lines)
        if len(val) > 1020:
            val = val[:1015] + "\n..."
        fields.append((et(lang, "pub_items_field"), val, False))

    if split_items or settlements:
        if transfers:
            t_lines = [
                f"⏳ **{t['from_name']}** ➔ **{t['to_name']}**: `{fmt_money(guild_id, t['cents'])}`"
                for t in transfers
            ]
            t_val = "\n".join(t_lines)
            if len(t_val) > 1020:
                t_val = t_val[:1015] + "\n..."
        else:
            t_val = et(lang, "pub_all_settled")
        fields.append((et(lang, "pub_net_field"), t_val, False))

    return fields


def build_ephemeral_expense_embed(guild_id, tourn_id: str, event_title: str, viewer_id: str, lang: str = "en") -> discord.Embed:
    expenses, settlements = data_manager.get_tournament_expenses_full(guild_id, tourn_id)
    transfers, _names, onsite_items = data_manager.calculate_tournament_net_debts(expenses, settlements)

    clean_title = (event_title or "").replace("\u200b", "").strip()
    embed = discord.Embed(
        title=et(lang, "eph_title", title=clean_title),
        color=discord.Color.gold()
    )
    embed.set_footer(text=et(lang, "eph_footer", cid=tourn_id))

    if not expenses and not settlements:
        embed.description = et(lang, "eph_empty")
        return embed

    my_to_pay = [t for t in transfers if t["from_id"] == str(viewer_id)]
    my_to_get = [t for t in transfers if t["to_id"] == str(viewer_id)]
    my_onsite = [
        (e["title"], sh["share_cents"])
        for e in onsite_items
        for sh in e["shares"]
        if sh["user_id"] == str(viewer_id) and not sh["onsite_paid"]
    ]

    personal_lines = []
    for t in my_to_pay:
        personal_lines.append(et(lang, "eph_my_pay", name=t["to_name"], amt=fmt_money(guild_id, t["cents"])))
    for t in my_to_get:
        personal_lines.append(et(lang, "eph_my_get", name=t["from_name"], amt=fmt_money(guild_id, t["cents"])))
    for title_on, cents_on in my_onsite:
        personal_lines.append(et(lang, "eph_my_onsite", title=title_on, amt=fmt_money(guild_id, cents_on)))

    if not personal_lines:
        personal_lines.append(et(lang, "eph_my_clear"))

    embed.add_field(name=et(lang, "eph_my_title"), value="\n".join(personal_lines)[:1024], inline=False)

    split_items = [e for e in expenses if e["payment_mode"] != "onsite"]
    if split_items or settlements:
        if transfers:
            net_txt = "\n".join(
                f"⏳ **{t['from_name']}** ➔ **{t['to_name']}**: `{fmt_money(guild_id, t['cents'])}`"
                for t in transfers
            )
        else:
            net_txt = et(lang, "pub_all_settled")
        embed.add_field(name=et(lang, "eph_net_title"), value=net_txt[:1024], inline=False)

    exp_lines = []
    for e in expenses:
        emoji, _ = get_cat_info(lang, e["category"])
        if e["payment_mode"] == "onsite":
            sh_txt = ", ".join(
                f"{'✅' if s['onsite_paid'] else '🏨'} {s['user_name']} ({fmt_money(guild_id, s['share_cents'])})"
                for s in e["shares"]
            )
            exp_lines.append(f"`#{e['id']}` {emoji} **{e['title']}** *({et(lang, 'eph_onsite_short')})* — {sh_txt}")
        else:
            sh_names = ", ".join(f"{s['user_name']} ({fmt_money(guild_id, s['share_cents'])})" for s in e["shares"])
            exp_lines.append(
                f"`#{e['id']}` {emoji} **{e['title']}** — `{fmt_money(guild_id, e['total_cents'])}` *({e['payer_name']})*\n"
                f"  └ {et(lang, 'eph_shares_lbl')}: {sh_names}"
            )
    if exp_lines:
        joined = "\n".join(exp_lines)
        if len(joined) > 1020:
            joined = joined[:1015] + "\n..."
        embed.add_field(name=et(lang, "eph_items_title"), value=joined, inline=False)

    if settlements:
        st_lines = [
            f"✅ **{s['from_name']}** ➔ **{s['to_name']}**: `{fmt_money(guild_id, s['amount_cents'])}`"
            for s in settlements[-10:]
        ]
        embed.add_field(name=et(lang, "eph_settled_title"), value="\n".join(st_lines)[:1024], inline=False)

    return embed


async def refresh_main_tournament_message(main_msg: discord.Message):
    if not main_msg or not main_msg.guild:
        return
    try:
        from commands.tournaments import TournamentView
        g_lang = i18n.get_guild_lang(main_msg.guild.id)
        await TournamentView(g_lang).update_embed(main_msg)
    except Exception as e:
        print(f"Expense Embed Sync Error: {e}")


class ExpenseAmountModal(ui.Modal):
    def __init__(self, guild_id, u_lang: str, tourn_id: str, event_title: str, main_msg: discord.Message,
                 category: str, payment_mode: str, payer_id: str, payer_name: str,
                 beneficiaries: list[tuple[str, str]]):
        m_title = et(u_lang, "modal_title_onsite" if payment_mode == "onsite" else "modal_title_split")
        super().__init__(title=m_title[:45])
        self.guild_id = guild_id
        self.u_lang = u_lang
        self.tourn_id = tourn_id
        self.event_title = event_title
        self.main_msg = main_msg
        self.category = category
        self.payment_mode = payment_mode
        self.payer_id = payer_id
        self.payer_name = payer_name
        self.beneficiaries = beneficiaries

        curr_code, _sym, dec, _pos = get_guild_currency_spec(guild_id)
        self.example_val = "5000" if dec == 0 else ("120,00" if u_lang in ("de", "cs", "it") else "120.00")

        self.exp_title = ui.TextInput(
            label=et(u_lang, "modal_lbl_title")[:45],
            placeholder=et(u_lang, "modal_ph_title")[:100],
            required=True,
            max_length=80
        )
        self.amount_input = ui.TextInput(
            label=et(u_lang, "modal_lbl_amt", curr=curr_code, example=self.example_val)[:45],
            placeholder=self.example_val,
            required=True,
            max_length=20
        )
        self.calc_type = ui.TextInput(
            label=et(u_lang, "modal_lbl_calc")[:45],
            default="total",
            required=True,
            max_length=20
        )
        self.add_item(self.exp_title)
        self.add_item(self.amount_input)
        self.add_item(self.calc_type)

    async def on_submit(self, interaction: discord.Interaction):
        minor = parse_money_to_minor(self.guild_id, self.amount_input.value)
        if not minor:
            await interaction.response.send_message(
                et(self.u_lang, "err_invalid_amt", example=self.example_val),
                ephemeral=True
            )
            return

        ctype = self.calc_type.value.strip().lower()
        is_per_person = ctype in (
            "per_person", "per person", "pro_person", "pro person",
            "einzeln", "pp", "p", "person", "osoba", "1人あたり"
        )

        count = len(self.beneficiaries)
        shares = []
        if is_per_person:
            total_minor = minor * count
            for uid, uname in self.beneficiaries:
                shares.append((uid, uname, minor))
        else:
            total_minor = minor
            base = minor // count
            rem = minor % count
            for idx, (uid, uname) in enumerate(self.beneficiaries):
                shares.append((uid, uname, base + (1 if idx < rem else 0)))

        await interaction.response.defer(ephemeral=True)

        exp_id = data_manager.create_tournament_expense(
            guild_id=interaction.guild_id,
            custom_id=self.tourn_id,
            title=self.exp_title.value.strip(),
            category=self.category,
            payer_id=self.payer_id,
            payer_name=self.payer_name,
            total_cents=total_minor,
            payment_mode=self.payment_mode,
            created_by=interaction.user.id,
            shares=shares
        )

        if not exp_id:
            await interaction.followup.send(i18n.t(self.u_lang, "db_error"), ephemeral=True)
            return

        await refresh_main_tournament_message(self.main_msg)

        g_lang = i18n.get_guild_lang(interaction.guild_id)
        emoji, cat_name = get_cat_info(g_lang, self.category)
        clean_event = (self.event_title or "").replace("\u200b", "").strip()
        jump_line = et(g_lang, "jump_tournament", url=self.main_msg.jump_url) if self.main_msg else ""

        dm_sent = 0
        for uid, _uname, s_minor in shares:
            if not str(uid).isdigit() or str(uid) == str(interaction.user.id):
                continue
            if self.payment_mode == "split" and str(uid) == str(self.payer_id):
                continue

            if self.payment_mode == "onsite":
                dm_title = et(g_lang, "dm_onsite_title", event=clean_event)
                dm_desc = et(
                    g_lang, "dm_onsite_desc",
                    event=clean_event, emoji=emoji, title=self.exp_title.value.strip(),
                    cat=cat_name, amt=fmt_money(interaction.guild_id, s_minor), jump=jump_line
                )
                dm_color = discord.Color.blue()
            else:
                dm_title = et(g_lang, "dm_split_title", event=clean_event)
                dm_desc = et(
                    g_lang, "dm_split_desc",
                    event=clean_event, emoji=emoji, title=self.exp_title.value.strip(),
                    cat=cat_name, payer=self.payer_name,
                    amt=fmt_money(interaction.guild_id, s_minor),
                    total=fmt_money(interaction.guild_id, total_minor),
                    jump=jump_line
                )
                dm_color = discord.Color.gold()

            dm_emb = discord.Embed(title=dm_title, description=dm_desc, color=dm_color, timestamp=datetime.datetime.now())
            guild_label = interaction.guild.name if interaction.guild else data_manager.BOT_NAME
            dm_emb.set_footer(text=f"ID: {self.tourn_id} • {guild_label}")

            try:
                target_user = interaction.client.get_user(int(uid)) or await interaction.client.fetch_user(int(uid))
                if target_user:
                    await target_user.send(embed=dm_emb)
                    dm_sent += 1
            except Exception:
                pass

        await interaction.followup.send(
            et(
                self.u_lang, "saved_msg",
                title=self.exp_title.value.strip(),
                amt=fmt_money(interaction.guild_id, total_minor),
                count=count,
                dms=dm_sent
            ),
            ephemeral=True
        )


class AddExpenseSetupView(ui.View):
    def __init__(self, guild_id, u_lang: str, tourn_id: str, event_title: str, main_msg: discord.Message,
                 invoker: discord.Member, participants: list[tuple[str, str]]):
        super().__init__(timeout=180)
        self.guild_id = guild_id
        self.u_lang = u_lang
        self.tourn_id = tourn_id
        self.event_title = event_title
        self.main_msg = main_msg
        self.participants = participants
        self.p_dict = {uid: name for uid, name in participants}

        self.category = "hotel"
        self.payment_mode = "split"
        self.payer_id = str(invoker.id)
        self.payer_name = get_clean_guest_name(invoker.display_name)
        self.selected_beneficiaries: list[str] = []

        cat_opts = [
            discord.SelectOption(label=et(u_lang, "cat_hotel"), value="hotel", emoji="🏨", default=True),
            discord.SelectOption(label=et(u_lang, "cat_car"), value="car", emoji="🚗"),
            discord.SelectOption(label=et(u_lang, "cat_fee"), value="fee", emoji="🏆"),
            discord.SelectOption(label=et(u_lang, "cat_other"), value="other", emoji="🍕")
        ]
        self.cat_sel = ui.Select(placeholder=et(u_lang, "ph_cat"), options=cat_opts, row=0)
        self.cat_sel.callback = self._on_cat
        self.add_item(self.cat_sel)

        mode_opts = [
            discord.SelectOption(
                label=et(u_lang, "mode_split_lbl")[:95],
                description=et(u_lang, "mode_split_desc")[:100],
                value="split", emoji="💸", default=True
            ),
            discord.SelectOption(
                label=et(u_lang, "mode_onsite_lbl")[:95],
                description=et(u_lang, "mode_onsite_desc")[:100],
                value="onsite", emoji="🏨"
            )
        ]
        self.mode_sel = ui.Select(placeholder=et(u_lang, "ph_mode"), options=mode_opts, row=1)
        self.mode_sel.callback = self._on_mode
        self.add_item(self.mode_sel)

        ben_opts = [
            discord.SelectOption(
                label=et(u_lang, "all_committed", count=len(participants))[:95],
                description=et(u_lang, "all_committed_desc")[:100],
                value="__ALL__", emoji="👥"
            )
        ]
        for uid, uname in participants[:24]:
            ben_opts.append(discord.SelectOption(label=uname[:95], value=uid, emoji="👤"))

        self.ben_sel = ui.Select(
            placeholder=et(u_lang, "ph_ben"),
            min_values=1,
            max_values=len(ben_opts),
            options=ben_opts,
            row=2
        )
        self.ben_sel.callback = self._on_ben
        self.add_item(self.ben_sel)

        payer_opts = [
            discord.SelectOption(
                label=et(u_lang, "me_payer", name=self.payer_name)[:95],
                value=self.payer_id, emoji="💳", default=True
            )
        ]
        seen_p = {self.payer_id}
        for uid, uname in participants:
            if uid in seen_p:
                continue
            seen_p.add(uid)
            payer_opts.append(discord.SelectOption(label=uname[:95], value=uid, emoji="👤"))
            if len(payer_opts) >= 25:
                break

        self.payer_sel = ui.Select(placeholder=et(u_lang, "ph_payer"), options=payer_opts, row=3)
        self.payer_sel.callback = self._on_payer
        self.add_item(self.payer_sel)

        btn_next = ui.Button(label=et(u_lang, "btn_next_modal"), style=discord.ButtonStyle.success, emoji="➡️", row=4)
        btn_next.callback = self._on_next
        self.add_item(btn_next)

    async def _on_cat(self, i: discord.Interaction):
        self.category = self.cat_sel.values[0]
        await i.response.defer()

    async def _on_mode(self, i: discord.Interaction):
        self.payment_mode = self.mode_sel.values[0]
        await i.response.defer()

    async def _on_ben(self, i: discord.Interaction):
        if "__ALL__" in self.ben_sel.values:
            self.selected_beneficiaries = [uid for uid, _ in self.participants]
        else:
            self.selected_beneficiaries = list(self.ben_sel.values)
        await i.response.defer()

    async def _on_payer(self, i: discord.Interaction):
        pid = self.payer_sel.values[0]
        self.payer_id = pid
        if pid == str(i.user.id):
            self.payer_name = get_clean_guest_name(i.user.display_name)
        else:
            self.payer_name = self.p_dict.get(pid, f"User {pid}")
        await i.response.defer()

    async def _on_next(self, i: discord.Interaction):
        if not self.selected_beneficiaries:
            await i.response.send_message(et(self.u_lang, "err_pick_ben"), ephemeral=True)
            return
        chosen_tuples = [(uid, self.p_dict.get(uid, f"User {uid}")) for uid in self.selected_beneficiaries]
        await i.response.send_modal(
            ExpenseAmountModal(
                guild_id=self.guild_id,
                u_lang=self.u_lang,
                tourn_id=self.tourn_id,
                event_title=self.event_title,
                main_msg=self.main_msg,
                category=self.category,
                payment_mode=self.payment_mode,
                payer_id=self.payer_id,
                payer_name=self.payer_name,
                beneficiaries=chosen_tuples
            )
        )


class SettleDebtSelect(ui.Select):
    def __init__(self, guild_id, u_lang: str, tourn_id: str, event_title: str, main_msg: discord.Message,
                 transfers: list[dict], onsite_items: list[dict], viewer_id: str, is_orga: bool):
        self.guild_id = guild_id
        self.u_lang = u_lang
        self.tourn_id = tourn_id
        self.event_title = event_title
        self.main_msg = main_msg
        self.transfers = transfers

        options = []
        for idx, t in enumerate(transfers):
            if is_orga or viewer_id in (t["from_id"], t["to_id"]):
                amt_str = fmt_money(guild_id, t["cents"])
                if viewer_id == t["from_id"]:
                    lbl = et(u_lang, "settle_paid_to", name=t["to_name"], amt=amt_str)
                    desc = et(u_lang, "settle_paid_desc")
                elif viewer_id == t["to_id"]:
                    lbl = et(u_lang, "settle_recv_from", name=t["from_name"], amt=amt_str)
                    desc = et(u_lang, "settle_recv_desc")
                else:
                    lbl = et(u_lang, "settle_orga", frm=t["from_name"], to=t["to_name"], amt=amt_str)
                    desc = et(u_lang, "settle_paid_desc")
                options.append(discord.SelectOption(label=lbl[:95], description=desc[:100], value=f"NET|{idx}", emoji="💸"))
            if len(options) >= 20:
                break

        for e in onsite_items:
            for sh in e["shares"]:
                if is_orga or viewer_id == sh["user_id"] or viewer_id == e["created_by"]:
                    state_txt = et(u_lang, "settle_onsite_open" if sh["onsite_paid"] else "settle_onsite_paid")
                    emoji = "↩️" if sh["onsite_paid"] else "🏨"
                    lbl = f"[{et(u_lang, 'eph_onsite_short')}] {e['title']} – {sh['user_name']} ({fmt_money(guild_id, sh['share_cents'])})"
                    options.append(discord.SelectOption(
                        label=lbl[:95],
                        description=state_txt[:100],
                        value=f"ONSITE|{e['id']}|{sh['user_id']}",
                        emoji=emoji
                    ))
                if len(options) >= 25:
                    break
            if len(options) >= 25:
                break

        super().__init__(placeholder=et(u_lang, "ph_settle"), options=options)

    async def callback(self, interaction: discord.Interaction):
        val = self.values[0]
        await interaction.response.defer(ephemeral=True)
        g_lang = i18n.get_guild_lang(interaction.guild_id)

        if val.startswith("NET|"):
            idx = int(val.split("|")[1])
            if idx >= len(self.transfers):
                await interaction.followup.send("❌ Entry outdated, please refresh.", ephemeral=True)
                return
            t = self.transfers[idx]
            ok = data_manager.add_tournament_settlement(
                guild_id=interaction.guild_id,
                custom_id=self.self_tourn_id if hasattr(self, "self_tourn_id") else self.tourn_id,
                from_id=t["from_id"],
                from_name=t["from_name"],
                to_id=t["to_id"],
                to_name=t["to_name"],
                amount_cents=t["cents"],
                confirmed_by=interaction.user.id
            )
            if not ok:
                await interaction.followup.send(i18n.t(self.u_lang, "db_error"), ephemeral=True)
                return

            await refresh_main_tournament_message(self.main_msg)

            other_id = t["to_id"] if str(interaction.user.id) == t["from_id"] else t["from_id"]
            amt_str = fmt_money(interaction.guild_id, t["cents"])
            if str(other_id).isdigit() and str(other_id) != str(interaction.user.id):
                clean_event = (self.event_title or "").replace("\u200b", "").strip()
                dm_emb = discord.Embed(
                    title=et(g_lang, "dm_settled_title", event=clean_event),
                    description=et(
                        g_lang, "dm_settled_desc",
                        actor=interaction.user.display_name, amt=amt_str,
                        frm=t["from_name"], to=t["to_name"], event=clean_event
                    ),
                    color=discord.Color.green(),
                    timestamp=datetime.datetime.now()
                )
                try:
                    u = interaction.client.get_user(int(other_id)) or await interaction.client.fetch_user(int(other_id))
                    if u:
                        await u.send(embed=dm_emb)
                except Exception:
                    pass

            await interaction.followup.send(
                et(self.u_lang, "settle_done", frm=t["from_name"], to=t["to_name"], amt=amt_str),
                ephemeral=True
            )

        elif val.startswith("ONSITE|"):
            _, eid_str, uid_str = val.split("|", 2)
            new_state = data_manager.toggle_onsite_share_paid(interaction.guild_id, int(eid_str), uid_str)
            if new_state is None:
                await interaction.followup.send(i18n.t(self.u_lang, "db_error"), ephemeral=True)
                return
            await refresh_main_tournament_message(self.main_msg)
            await interaction.followup.send(
                et(self.u_lang, "onsite_toggled_paid" if new_state else "onsite_toggled_open"),
                ephemeral=True
            )


class DeleteExpenseOrSettlementSelect(ui.Select):
    def __init__(self, guild_id, u_lang: str, tourn_id: str, main_msg: discord.Message,
                 expenses: list[dict], settlements: list[dict], viewer_id: str, is_orga: bool):
        self.guild_id = guild_id
        self.u_lang = u_lang
        self.tourn_id = tourn_id
        self.main_msg = main_msg

        options = []
        for e in expenses:
            if is_orga or viewer_id in (e["payer_id"], e["created_by"]):
                lbl = et(u_lang, "del_exp_lbl", id=e["id"], title=e["title"], amt=fmt_money(guild_id, e["total_cents"]))
                options.append(discord.SelectOption(
                    label=lbl[:95],
                    description=e["payer_name"][:100],
                    value=f"EXP|{e['id']}",
                    emoji="🗑️"
                ))
            if len(options) >= 20:
                break

        for s in settlements:
            if is_orga or viewer_id in (s["from_id"], s["to_id"], s["confirmed_by"]):
                lbl = et(u_lang, "del_set_lbl", frm=s["from_name"], to=s["to_name"], amt=fmt_money(guild_id, s["amount_cents"]))
                options.append(discord.SelectOption(
                    label=lbl[:95],
                    value=f"SET|{s['id']}",
                    emoji="↩️"
                ))
            if len(options) >= 25:
                break

        super().__init__(placeholder=et(u_lang, "ph_delete"), options=options)

    async def callback(self, interaction: discord.Interaction):
        kind, raw_id = self.values[0].split("|", 1)
        await interaction.response.defer(ephemeral=True)
        if kind == "EXP":
            ok = data_manager.delete_tournament_expense(interaction.guild_id, int(raw_id))
            msg = et(self.u_lang, "del_exp_done", id=raw_id) if ok else i18n.t(self.u_lang, "db_error")
        else:
            ok = data_manager.delete_tournament_settlement(interaction.guild_id, int(raw_id))
            msg = et(self.u_lang, "del_set_done") if ok else i18n.t(self.u_lang, "db_error")

        await refresh_main_tournament_message(self.main_msg)
        await interaction.followup.send(msg, ephemeral=True)


class ExpenseDashboardView(ui.View):
    def __init__(self, guild_id, tourn_id: str, event_title: str, main_msg: discord.Message, lang: str = "en"):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.tourn_id = tourn_id
        self.event_title = event_title
        self.main_msg = main_msg
        self.lang = lang

        self.btn_add.label = et(lang, "btn_add")
        self.btn_settle.label = et(lang, "btn_settle")
        self.btn_delete.label = et(lang, "btn_delete")
        self.btn_refresh.label = i18n.t(lang, "btn_refresh")

    @ui.button(label="Add Expense", style=discord.ButtonStyle.success, emoji="➕", row=0)
    async def btn_add(self, interaction: discord.Interaction, button: ui.Button):
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        if isinstance(interaction.user, discord.Member) and data_manager.is_member_observer(interaction.user):
            await interaction.response.send_message(i18n.t(u_lang, "observer_blocked"), ephemeral=True)
            return

        participants = get_tourn_participants_list(interaction.guild_id, self.tourn_id)
        is_orga = is_orga_user(interaction)
        invoker_is_part = any(uid == str(interaction.user.id) for uid, _ in participants)

        if not (is_orga or invoker_is_part):
            await interaction.response.send_message(et(u_lang, "err_only_part"), ephemeral=True)
            return

        if not participants:
            await interaction.response.send_message(et(u_lang, "err_no_parts"), ephemeral=True)
            return

        setup_view = AddExpenseSetupView(interaction.guild_id, u_lang, self.tourn_id, self.event_title, self.main_msg, interaction.user, participants)
        await interaction.response.send_message(et(u_lang, "setup_prompt"), view=setup_view, ephemeral=True)

    @ui.button(label="Mark Payment", style=discord.ButtonStyle.primary, emoji="💸", row=0)
    async def btn_settle(self, interaction: discord.Interaction, button: ui.Button):
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        expenses, settlements = data_manager.get_tournament_expenses_full(interaction.guild_id, self.tourn_id)
        transfers, _names, onsite_items = data_manager.calculate_tournament_net_debts(expenses, settlements)
        is_orga = is_orga_user(interaction)
        viewer_id = str(interaction.user.id)

        sel = SettleDebtSelect(
            interaction.guild_id, u_lang, self.tourn_id, self.event_title,
            self.main_msg, transfers, onsite_items, viewer_id, is_orga
        )
        if not sel.options:
            await interaction.response.send_message(et(u_lang, "no_open_settle"), ephemeral=True)
            return

        v = ui.View(timeout=120)
        v.add_item(sel)
        await interaction.response.send_message(et(u_lang, "settle_prompt"), view=v, ephemeral=True)

    @ui.button(label="Delete / Undo", style=discord.ButtonStyle.danger, emoji="🗑️", row=0)
    async def btn_delete(self, interaction: discord.Interaction, button: ui.Button):
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        expenses, settlements = data_manager.get_tournament_expenses_full(interaction.guild_id, self.tourn_id)
        is_orga = is_orga_user(interaction)
        viewer_id = str(interaction.user.id)

        sel = DeleteExpenseOrSettlementSelect(
            interaction.guild_id, u_lang, self.tourn_id, self.main_msg,
            expenses, settlements, viewer_id, is_orga
        )
        if not sel.options:
            await interaction.response.send_message(et(u_lang, "no_deletable"), ephemeral=True)
            return

        v = ui.View(timeout=120)
        v.add_item(sel)
        await interaction.response.send_message(et(u_lang, "del_prompt"), view=v, ephemeral=True)

    @ui.button(label="Refresh", style=discord.ButtonStyle.secondary, emoji="🔄", row=0)
    async def btn_refresh(self, interaction: discord.Interaction, button: ui.Button):
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        emb = build_ephemeral_expense_embed(interaction.guild_id, self.tourn_id, self.event_title, str(interaction.user.id), u_lang)
        await interaction.response.edit_message(embed=emb, view=self)


class Expenses(commands.Cog):
    def __init__(self, bot):
        self.bot = bot


async def setup(bot):
    await bot.add_cog(Expenses(bot))
