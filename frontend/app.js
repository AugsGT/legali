// One chat per browser tab. The server keeps its history under this id.
let currentSessionId = sessionStorage.getItem('sessionId') || crypto.randomUUID();
sessionStorage.setItem('sessionId', currentSessionId);
const INCOMPLETE = 'This answer is incomplete.';

document.addEventListener('DOMContentLoaded', () => {
    const searchInput = document.getElementById('searchInput');
    const searchButton = document.getElementById('searchButton');

    // Handle Enter Key & Button Click
    if (searchInput && searchButton) {
        searchInput.addEventListener('keypress', (e) => {
            if (e.key === 'Enter') handleSearch(searchInput.value);
        });
        searchButton.addEventListener('click', () => {
            handleSearch(searchInput.value);
        });
    }

    if (document.getElementById('resultsSection')) restoreLastAnswer();

    // Handle "Try Asking" Chips
    const chips = document.querySelectorAll('.suggested-chip');
    chips.forEach(chip => {
        chip.addEventListener('click', () => {
            const query = chip.getAttribute('data-query');
            if (query) {
                if (searchInput) searchInput.value = query;
                handleSearch(query);
            }
        });
    });
});

// Shows the answer area instead of the welcome text
function showResults() {
    document.getElementById('heroSection')?.classList.add('hidden');
    document.getElementById('chipsContainer')?.classList.add('hidden');
    const resultsSection = document.getElementById('resultsSection');
    resultsSection?.classList.remove('hidden');
    resultsSection?.classList.add('flex');
}

// After a reload, shows the last question and answer of this tab's chat
async function restoreLastAnswer() {
    try {
        const response = await fetch(`/api/sessions/${currentSessionId}/messages`);
        if (!response.ok) return;
        const messages = (await response.json()).messages;
        if (messages.length < 2) return;
        const [question, answer] = messages.slice(-2);
        const searchInput = document.getElementById('searchInput');
        // Do not replace something the user has started
        if (searchInput.value || !document.getElementById('resultsSection').classList.contains('hidden')) return;
        searchInput.value = question.content;
        showResults();
        document.getElementById('answerContent').innerHTML = formatAnswer(answer.content);
    } catch (error) {
        console.error("Could not restore the chat:", error);
    }
}

async function handleSearch(query) {
    if (!query || !query.trim()) return;
    query = query.trim();

    const answerContent = document.getElementById('answerContent');
    const citationsWrapper = document.getElementById('citationsWrapper');
    const citationsContainer = document.getElementById('citationsContainer');

    // 1. SINGLE PAGE UI TRANSITION (No Redirect!)
    showResults();
    if (citationsWrapper) citationsWrapper.classList.add('hidden');

    answerContent.innerHTML = `
        <div class="animate-pulse flex space-x-4">
            <div class="flex-1 space-y-4 py-1">
                <div class="h-4 bg-gray-200 dark:bg-gray-700 rounded w-3/4"></div>
                <div class="space-y-2">
                    <div class="h-4 bg-gray-200 dark:bg-gray-700 rounded"></div>
                    <div class="h-4 bg-gray-200 dark:bg-gray-700 rounded w-5/6"></div>
                </div>
            </div>
        </div>`;

    let fullAiText = "";
    try {
        // 2. Trigger Backend Stream
        const response = await fetch('/chat', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ query: query, session_id: currentSessionId })
        });

        if (!response.ok) throw new Error(await errorText(response));

        const reader = response.body.getReader();
        const decoder = new TextDecoder("utf-8");
        answerContent.innerHTML = ""; // Clear the loading pulse

        let buffer = "";
        let finished = false;

        while (true) {
            const { done, value } = await reader.read();
            if (done) break;

            // A network chunk can end in the middle of an event, so keep the rest
            buffer += decoder.decode(value, { stream: true });
            const lines = buffer.split('\n\n');
            buffer = lines.pop();

            for (const line of lines) {
                if (!line.startsWith('data: ')) continue;
                const dataObj = JSON.parse(line.substring(6));

                if (dataObj.error) throw new Error(dataObj.error);
                if (dataObj.done) finished = true;

                // Stream the AI Text
                if (dataObj.chunk) {
                    fullAiText += dataObj.chunk;
                    answerContent.innerHTML = formatAnswer(fullAiText);
                }

                // Display Citations
                if (dataObj.citations && dataObj.citations.length > 0) {
                    citationsWrapper.classList.remove('hidden');
                    citationsWrapper.classList.add('flex');
                    renderCitations(dataObj.citations, citationsContainer);
                }
            }
        }

        // The server says when an answer is complete
        if (!finished) throw new Error("The connection ended early");

    } catch (error) {
        console.error("Stream failed:", error);
        let message = error.message;
        if (error instanceof TypeError) message = "The server could not be reached";
        if (fullAiText) message = `${INCOMPLETE} ${message}`;
        // Whatever arrived stays on screen, marked as incomplete
        const partial = fullAiText ? formatAnswer(fullAiText) + '<br><br>' : '';
        answerContent.innerHTML = partial + `<span class="text-red-500">${escapeHtml(message)}</span>`;
    }
}

async function errorText(response) {
    if (response.status === 422) return "The question is empty or too long";
    try {
        const detail = (await response.json()).detail;
        if (typeof detail === 'string') return detail;
    } catch (error) {
        // The reply was not JSON
    }
    return "Server Error";
}

function formatAnswer(text) {
    let formatted = escapeHtml(text).replace(/\[(Section\s+[^\]]+)\]/g, '<span class="inline-flex items-center rounded-md bg-blue-50 px-2 py-0.5 text-xs font-bold text-primary ring-1 ring-inset ring-blue-700/10 mx-1">[$1]</span>');
    formatted = formatted.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
    return formatted.replace(/\n/g, '<br>');
}

// Model and corpus text must never be treated as HTML
function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}

// Render Citation Cards neatly using Tailwind
function renderCitations(citations, container) {
    container.innerHTML = '';
    citations.forEach(cit => {
        container.innerHTML += `
            <div class="rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-gray-700 dark:bg-gray-800 hover:border-primary transition-colors">
                <div class="mb-2 flex items-center justify-between">
                    <span class="rounded bg-blue-100 px-2 py-1 text-xs font-semibold text-blue-800 dark:bg-blue-900/30 dark:text-blue-300 ring-1 ring-inset ring-blue-700/10">${escapeHtml(cit.act)}</span>
                </div>
                <h4 class="font-bold text-gray-900 dark:text-white">${/^\d/.test(cit.section) ? 'Section ' : ''}${escapeHtml(cit.section)}</h4>
                <p class="text-xs text-gray-500 dark:text-gray-400 mt-1">${escapeHtml(cit.chapter)}</p>
            </div>
        `;
    });
}