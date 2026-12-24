// Plugin Composer: drafts saved on the device, and opening shared files.
// Mixed into composerApp() (composer-app.js).
(function () {
  'use strict';

  // What the form's fields need when a file leaves one out.
  const EMPTY_METADATA = {
    name: '', id: '', author: '', version: '1.0.0', description: '', category: 'custom',
    display_duration: 15, update_interval: 60, api_requirements: [], bgColor: { r: 0, g: 0, b: 0 },
  };

  // The JSON a request answered with, or an error carrying its message.
  async function answer(request) {
    const resp = await request;
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const error = new Error(data.message || `HTTP ${resp.status}`);
      error.data = data;
      throw error;
    }
    return data;
  }

  function state() {
    return {
      drafts: [],
      draftSlug: '',        // the saved draft this design came from, if any
      draftSavedAt: null,   // which save of it
      _designNumber: 0,     // counts designs opened; see _startDesign
      savingDraft: false,
    };
  }

  const methods = {
    // Another design is taking the editor's place. Keys typed for the last one
    // must not reach the new one's addresses, and answers still on their way
    // (which check _designNumber) are not about it.
    _startDesign() {
      this._designNumber++;
      this._dataSecrets = {};
      this.draftSlug = '';
      this.draftSavedAt = null;
    },
    _mayReplaceDesign() {
      const empty = !this.elements.length && !this.dataModel.dataSources.length && !this.dataModel.configVars.length;
      return !this.isDirty || empty
        || confirm('Open another design? Changes you have not saved will be lost.');
    },

    async loadDrafts() {
      try {
        this.drafts = (await answer(fetch('/composer/api/drafts'))).drafts;
      } catch (e) {
        this.drafts = [];
        this._setStatus('Could not load the drafts: ' + e.message, 'error');
      }
    },

    async saveDraft(replacing = this.draftSlug, opened = this.draftSavedAt) {
      if (this.savingDraft) return;
      if (!this.elements.length && !this.dataModel.dataSources.length) {
        this._setStatus('There is nothing to save yet', 'error');
        return;
      }
      this.savingDraft = true;
      const saved = JSON.stringify(this._buildPayload());
      const number = this._designNumber;
      try {
        const data = await answer(fetch('/composer/api/drafts', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ design: JSON.parse(saved), replacing, opened }),
        }));
        if (number !== this._designNumber) return;  // another design was opened meanwhile
        this.draftSlug = data.slug;
        this.draftSavedAt = data.saved_at;
        // Edits made while it was saving are still unsaved.
        if (JSON.stringify(this._buildPayload()) === saved) {
          this.isDirty = false;
          this._forgetAutosave();
        }
        this._setStatus(`Draft "${data.slug}" saved. Find it under Open, on any device.`, 'success');
      } catch (e) {
        const other = e.data?.status === 'exists' ? e.data.slug : '';
        if (number !== this._designNumber) {
          this._setStatus('The design you had open before was not saved: ' + e.message, 'error');
        } else if (other) {
          this.savingDraft = false;
          if (confirm(`There is already a draft called "${other}". ${e.message}\n\nReplace it with this design?`)) {
            return await this.saveDraft(other, null);
          }
          this._setStatus('Not saved. To keep both, give this design another ID.', 'warning');
        } else {
          this._setStatus('Could not save the draft: ' + e.message, 'error');
        }
      } finally {
        this.savingDraft = false;
      }
    },

    async openDraft(slug) {
      if (!this._mayReplaceDesign()) return;
      try {
        const data = await answer(fetch(`/composer/api/drafts/${encodeURIComponent(slug)}`));
        this.showOpenModal = false;
        this._openDesign(data.design);
        this.draftSlug = slug;
        this.draftSavedAt = data.saved_at;
        this.isDirty = false;
        this._setStatus(`Opened draft: ${slug}`, 'success');
      } catch (e) {
        this._setStatus('Could not open the draft: ' + e.message, 'error');
      }
    },

    async deleteDraft(draft) {
      if (!confirm(`Delete the draft "${draft.name}"? This cannot be undone.`)) return;
      try {
        await answer(fetch(`/composer/api/drafts/${encodeURIComponent(draft.slug)}`, { method: 'DELETE' }));
        if (this.draftSlug === draft.slug) { this.draftSlug = ''; this.draftSavedAt = null; }
      } catch (e) {
        this._setStatus('Could not delete the draft: ' + e.message, 'error');
      }
      await this.loadDrafts();
    },

    // Installing keeps the design with the plugin, so its draft is done --
    // unless it was saved again since, from another browser.
    async _dropDraft({ slug, savedAt }) {
      if (!slug || savedAt === null) return;
      try {
        await answer(fetch(`/composer/api/drafts/${encodeURIComponent(slug)}`, {
          method: 'DELETE',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ saved_at: savedAt }),
        }));
      } catch (e) {
        console.warn('The draft was not removed:', e);
      }
    },

    // A ZIP or design file from someone else, or from another device.
    async openSharedFile(file) {
      if (!this._mayReplaceDesign()) return;
      const form = new FormData();
      form.append('file', file);
      try {
        const data = await answer(fetch('/composer/api/shared?open=1', { method: 'POST', body: form }));
        this._openDesign(data.design);
        this.isDirty = false;
        this._setStatus('Design loaded', 'success');
      } catch (e) {
        this._setStatus('Could not open the file: ' + e.message, 'error');
      }
    },

    _openDesign(design) {
      this._applyState({ ...design, metadata: { ...EMPTY_METADATA, ...design.metadata } });
      this._idAutoGenerated = !this.metadata.id;
      this._startDesign();
      this._snapshot();
      this.render();
    },
  };

  window.ComposerDrafts = { state, methods };
})();
