Feature: Perfect Crew Web UI
  As a user running Perfect Crew locally
  I want every screen, modal, and interactive workflow to work without errors

  Scenario: Configuring settings preserves saved API keys when left blank
    Given an empty Perfect Crew office with no settings configured
    When I open the app in the browser
    And I open Settings and save "Indie software studio" with an OpenRouter key
    And I reopen Settings and update About to "Updated indie studio" with blank keys
    Then the saved config still has OpenRouter configured and About "Updated indie studio"
    And there are no browser console or page errors

  Scenario: Switching scenes, browsing the roster, and clicking an agent without position jump
    Given a Perfect Crew office with active employees "Maya" and "Leo"
    When I open the app in the browser
    Then I see "Maya" and "Leo" on the scene stage
    When I switch to the next scene backdrop
    Then the active scene backdrop changes
    When I press and click "Maya" on the scene stage
    Then "Maya" did not shift position on mouse press
    And I am on the detail page for "Maya"
    When I return to the crew view and switch to the Roster layout
    And I filter the roster by "Leo"
    Then the roster shows only "Leo"
    And there are no browser console or page errors

  Scenario: Hiring a candidate and discarding the hire during onboarding
    Given a configured Perfect Crew office with mocked LLM auditions
    When I open the app in the browser
    And I submit a job brief to interview candidates
    Then I see candidate "Maya" in the interview list
    When I hire candidate "Maya"
    Then I am on the onboarding screen for "Maya"
    When I discard the hire from onboarding
    Then I return to the crew view with no hired employees
    And there are no browser console or page errors

  Scenario: Adding permissions, starting Day 1, picking an avatar, copying SSH key, and dismissing attention
    Given a configured Perfect Crew office with mocked LLM auditions
    When I open the app in the browser
    And I submit a job brief to interview candidates
    And I hire candidate "Maya"
    And I add and remove a custom MCP "Wrong MCP" on onboarding
    And I add a custom local folder "Docs" at "/tmp/docs" on onboarding
    And I start Day 1
    Then "Maya" appears on the scene stage
    Given "Maya" is flagged with attention note "Please sign into X"
    When I reload the page
    Then "Maya" shows the attention bubble "Please sign into X" without hovering
    When I open "Maya" from the scene stage
    Then I see the attention banner "Please sign into X"
    When I dismiss the attention banner
    Then the attention banner is hidden
    When I pick avatar 7 in the avatar picker modal
    Then "Maya" has avatar 7 persisted
    When I copy the SSH key for "Maya"
    Then a toast confirms "Maya"'s SSH public key was copied
    And there are no browser console or page errors

  Scenario: Chatting with one working agent does not block or overwrite another agent
    Given a Perfect Crew office with active employees "Maya" and "Leo" and a slow chat for "Maya"
    When I open the app in the browser
    And I click "Maya" on the scene stage and open the Chat tab
    And I send the chat message "Run deep audit"
    Then the chat view shows "Maya is working…"
    When I navigate back to the crew and open "Leo"'s Chat tab
    Then the chat composer for "Leo" is enabled and not marked working
    When I send the chat message "Quick hello"
    Then the chat feed for "Leo" shows the reply "Leo reply: Quick hello"
    And the chat feed renders a Markdown link and table for "Leo"
    When the slow chat for "Maya" finishes
    Then I am still viewing "Leo" with reply "Leo reply: Quick hello"
    And there are no browser console or page errors

  Scenario: Reading a continuous conversation while the employee checks in
    Given a Perfect Crew office with active employees "Maya" and "Leo"
    And "Maya" has a long reply with tool calls and a schedule update
    When I open the app in the browser
    And I open "Maya" from the scene stage
    Then the reader opens on the reply with the activity collapsed
    And I see run times and a check-in button in Chat and Journal
    When I scroll down the reply and "Maya" checks in again
    Then the reader keeps my place
    And I can scroll to new messages without losing my draft
    When I reload the page
    And I open "Maya" from the scene stage
    Then I resume at the latest message without an unread divider
    And there are no browser console or page errors

  Scenario: Identifying the reminder behind a resumed reply
    Given a Perfect Crew office with active employees "Maya" and "Leo"
    And employee replies are mocked
    And "Maya" resumed a scheduled reminder
    When I open the app in the browser
    And I open "Maya" from the scene stage
    Then I can expand the original reminder above the resumed reply
    When I send the chat message "[Automated Schedule Check] What does this mean?"
    Then the chat feed for "Maya" shows the reply "Maya reply: [Automated Schedule Check] What does this mean?"
    And there are no browser console or page errors

  Scenario: Restoring progress within a long reply and finding new messages after a reload
    Given a Perfect Crew office with active employees "Maya" and "Leo"
    And "Maya" has a long reply with tool calls and a schedule update
    When I open the app in the browser
    And I open "Maya" from the scene stage
    And I read part of the long reply
    And I reload the page
    And I open "Maya" from the scene stage
    Then I resume partway through the long reply
    When I jump to the bottom and return to the crew
    And "Maya" sends two updates while I am away
    And I reload the page
    And I open "Maya" from the scene stage
    Then I see the unread divider and the first new update
    And there are no browser console or page errors

  Scenario: Escape closes one layer at a time and keeps chat drafts separate
    Given a Perfect Crew office with active employees "Maya" and "Leo"
    And "Maya" has a long reply with tool calls and a schedule update
    When I open the app in the browser
    And I open "Maya" from the scene stage
    Then Escape backs out of dialogs, activity and permissions before leaving the employee
    And Escape leaves my draft with the right employee
    And Escape closes the narrow profile before returning to the crew
    And there are no browser console or page errors

  Scenario: Escape follows the hiring steps
    Given a configured Perfect Crew office with mocked LLM auditions
    When I open the app in the browser
    And I submit a job brief to interview candidates
    Then I see candidate "Maya" in the interview list
    And Escape returns to my brief and then the crew
    And there are no browser console or page errors

  Scenario: Starting a check-in early from the employee profile
    Given a Perfect Crew office with active employees "Maya" and "Leo" and a slow chat for "Maya"
    And "Maya" has a scheduled reminder
    When I open the app in the browser
    And I open "Maya" from the scene stage
    And I run the check-in now
    Then the chat view shows "Maya is working…"
    And the reminder runs once and the button becomes available again
    And there are no browser console or page errors

  Scenario: An accepted check-in fails before the first response
    Given a Perfect Crew office with active employees "Maya" and "Leo"
    And check-ins fail before reaching the model
    When I open the app in the browser
    And I open "Maya" from the scene stage
    And I start a check-in from Journal
    Then I see the check-in error and can retry
    And there are no browser console or page errors

  Scenario: Dropping, pasting and picking images in employee chat
    Given a Perfect Crew office with active employees "Maya" and "Leo"
    And employee replies are mocked
    When I open the app in the browser
    And I open "Maya" from the scene stage
    And I drop two images and remove one
    Then the image draft stays with Maya
    When I send the chat message "What do you see?"
    Then the employee receives the caption and image
    When I paste an image and choose another to send without text
    And I reload the page
    And I open "Maya" from the scene stage
    Then I can open the saved images in chat
    And there are no browser console or page errors

  Scenario: Image draft survives a rejected send
    Given a Perfect Crew office with active employees "Maya" and "Leo"
    When I open the app in the browser
    And I open "Maya" from the scene stage
    And I drop two images and remove one
    And the server rejects my captioned image
    Then my caption and image are ready to retry

  Scenario: A delayed page load cannot replace the selected employee
    Given a Perfect Crew office with active employees "Maya" and "Leo"
    When I open the app in the browser
    And I open Leo while Maya is still loading
    Then I am on the detail page for "Leo"
    And there are no browser console or page errors
