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
