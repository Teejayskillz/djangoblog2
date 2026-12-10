(function () {
  'use strict';

  function start() {
    var form = document.querySelector('#post') || document.querySelector('#post-form') || document.querySelector('form');
    var slug = document.getElementById('id_slug');
    var focus = document.getElementById('id_seo_focus_keyphrase');
    if (!form || !slug || !focus || document.getElementById('seo-live-panel')) return;

    var field = function (name) { return document.getElementById('id_' + name); };
    var title = field('title');
    var seoTitle = field('seo_title');
    var description = field('seo_description');
    var excerpt = field('excerpt');
    var socialTitle = field('social_title');
    var socialDescription = field('social_description');
    var socialImage = field('social_image');
    var canonical = field('canonical_url');
    var imageAlt = field('featured_image_alt');
    var contentInput = field('content');
    if (!title || !seoTitle || !description || !contentInput) return;

    var siteRoot = slug.getAttribute('data-seo-site-root') || window.location.origin;
    var siteName = slug.getAttribute('data-seo-site-name') || document.title;
    var urlPattern = slug.getAttribute('data-seo-url-pattern') || '/{slug}/';
    var categories = {};
    try { categories = JSON.parse(slug.getAttribute('data-seo-categories') || '{}'); } catch (ignore) {}

    var panel = document.createElement('section');
    panel.id = 'seo-live-panel';
    panel.setAttribute('aria-live', 'polite');
    panel.innerHTML =
      '<style>' +
      '#seo-live-panel{border:1px solid #c3c4c7;background:#fff;margin:18px 0;padding:16px;border-radius:4px;color:#1d2327}' +
      '#seo-live-panel h2{margin:0 0 12px;font-size:18px}#seo-live-panel h3{margin:16px 0 8px;font-size:15px}' +
      '.seo-live-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px}' +
      '.seo-live-card{border:1px solid #dcdcde;border-radius:4px;padding:12px;min-width:0}' +
      '.seo-live-preview{font-family:Arial,sans-serif}.seo-live-site{font-size:14px;color:#202124}.seo-live-url{font-size:12px;color:#4d5156;overflow-wrap:anywhere}' +
      '.seo-live-link{font-size:20px;color:#1a0dab;line-height:1.3;margin:3px 0}.seo-live-description{font-size:14px;color:#4d5156;line-height:1.45}' +
      '.seo-live-score{font-size:15px;font-weight:600}.seo-live-score.green{color:#16803c}.seo-live-score.orange{color:#b26200}.seo-live-score.red{color:#b32d2e}' +
      '.seo-live-checks{list-style:none;padding:0;margin:6px 0}.seo-live-checks li{padding:5px 0;border-bottom:1px solid #f0f0f1;font-size:13px}' +
      '.seo-live-checks .green:before{content:"● ";color:#16803c}.seo-live-checks .orange:before{content:"● ";color:#b26200}.seo-live-checks .red:before{content:"● ";color:#b32d2e}' +
      '.seo-live-social{display:flex;gap:10px;align-items:flex-start}.seo-live-social img{width:96px;height:72px;object-fit:cover;background:#f0f0f1}' +
      '.seo-live-meter{height:8px;background:#dcdcde;border-radius:8px;overflow:hidden;margin:6px 0}.seo-live-meter span{display:block;height:100%;width:0;transition:width .2s}' +
      '@media(max-width:600px){#seo-live-panel{padding:10px}.seo-live-social{display:block}.seo-live-social img{margin-bottom:6px}}' +
      '</style>' +
      '<h2>SEO &amp; readability analysis</h2>' +
      '<div class="seo-live-grid">' +
      '<div class="seo-live-card"><strong>Google search preview</strong><div class="seo-live-preview">' +
      '<div class="seo-live-site" data-preview-site></div><div class="seo-live-url" data-preview-url></div>' +
      '<div class="seo-live-link" data-preview-title></div><div class="seo-live-description" data-preview-description></div></div></div>' +
      '<div class="seo-live-card"><strong>Social sharing preview</strong><div class="seo-live-social">' +
      '<img data-social-preview alt=""><div><div class="seo-live-link" data-social-title></div>' +
      '<div class="seo-live-description" data-social-description></div></div></div></div>' +
      '<div class="seo-live-card"><div class="seo-live-score" data-seo-score></div><div class="seo-live-meter"><span data-seo-meter></span></div>' +
      '<ul class="seo-live-checks" data-seo-checks></ul></div>' +
      '<div class="seo-live-card"><div class="seo-live-score" data-readability-score></div><div class="seo-live-meter"><span data-readability-meter></span></div>' +
      '<ul class="seo-live-checks" data-readability-checks></ul></div></div>';

    var anchor = focus.closest('fieldset') || focus.closest('table.form-table') || focus.closest('.form-row') || focus.parentElement;
    anchor.insertAdjacentElement('afterend', panel);

    var manuallySet = {};
    ['seo_title', 'seo_description', 'slug', 'social_title', 'social_description', 'featured_image_alt'].forEach(function (name) {
      var input = field(name);
      if (!input) return;
      manuallySet[name] = Boolean((input.value || '').trim());
      input.addEventListener('input', function () { manuallySet[name] = true; update(); });
    });

    function slugify(value) {
      return (value || '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '')
        .toLowerCase().replace(/[^a-z0-9\s-]/g, '').trim().replace(/[\s-]+/g, '-').replace(/^-|-$/g, '');
    }

    function wordCount(text) { return (text.match(/\b[\w'-]+\b/g) || []).length; }
    function sentences(text) { return text.match(/[^.!?]+[.!?]+|[^.!?]+$/g) || []; }
    function syllables(word) {
      var value = word.toLowerCase().replace(/[^a-z]/g, '');
      if (value.length < 4) return 1;
      value = value.replace(/(?:e|es|ed)$/, '');
      return Math.max(1, (value.match(/[aeiouy]{1,2}/g) || []).length);
    }
    function textContent(html) {
      var doc = new DOMParser().parseFromString(html || '', 'text/html');
      return { doc: doc, text: (doc.body.textContent || '').replace(/\s+/g, ' ').trim() };
    }
    function rating(status) { return status === 'green' ? 1 : status === 'orange' ? 0.5 : 0; }
    function statusClass(score) { return score >= 80 ? 'green' : score >= 55 ? 'orange' : 'red'; }

    function drawChecks(list, items) {
      list.textContent = '';
      items.forEach(function (item) {
        var li = document.createElement('li');
        li.className = item.status;
        li.textContent = item.message;
        list.appendChild(li);
      });
    }

    function scoreGroup(label, items, output, meter) {
      var score = Math.round(items.reduce(function (total, item) { return total + rating(item.status); }, 0) * 100 / Math.max(items.length, 1));
      var tone = statusClass(score);
      output.className = 'seo-live-score ' + tone;
      output.textContent = label + ': ' + score + '/100 - ' + (tone === 'green' ? 'Good' : tone === 'orange' ? 'Needs improvement' : 'Problem detected');
      meter.style.width = score + '%';
      meter.style.backgroundColor = tone === 'green' ? '#16803c' : tone === 'orange' ? '#b26200' : '#b32d2e';
      return score;
    }

    var duplicateState = { checked: false, title: false, description: false };
    var duplicateTimer;
    function checkDuplicates() {
      if (!seoTitle.value.trim() && !description.value.trim()) return;
      var params = new URLSearchParams({
        seo_title: seoTitle.value.trim(),
        seo_description: description.value.trim(),
        post_id: slug.getAttribute('data-seo-post-id') || ''
      });
      fetch('/seo/duplicates/?' + params.toString(), { credentials: 'same-origin' })
        .then(function (response) {
          if (!response.ok) throw new Error('Duplicate check unavailable');
          return response.json();
        })
        .then(function (data) {
          duplicateState = {
            checked: true,
            title: Boolean(data.duplicate_title),
            description: Boolean(data.duplicate_description)
          };
          update();
        })
        .catch(function () {
          duplicateState.checked = false;
          update();
        });
    }

    function update() {
      if (!title.value.trim()) return;
      var bodyEditor = document.querySelector('.ck-editor__editable[contenteditable="true"]');
      var body = textContent(bodyEditor ? bodyEditor.innerHTML : contentInput.value);
      if (!manuallySet.seo_description && !description.value.trim()) {
        var intro = excerpt && excerpt.value.trim() ? excerpt.value.trim() :
          ((body.doc.querySelector('p') && body.doc.querySelector('p').textContent) || '').trim();
        if (intro) description.value = intro.slice(0, 160);
      }
      if (socialTitle && !manuallySet.social_title) socialTitle.value = seoTitle.value || title.value;
      if (socialDescription && !manuallySet.social_description) socialDescription.value = description.value;
      var paragraphs = Array.prototype.slice.call(body.doc.querySelectorAll('p'))
        .map(function (node) { return (node.textContent || '').trim(); }).filter(Boolean);
      var headings = Array.prototype.slice.call(body.doc.querySelectorAll('h1,h2,h3,h4,h5,h6'));
      var headingText = headings.map(function (node) { return node.textContent; }).join(' ');
      var links = Array.prototype.slice.call(body.doc.querySelectorAll('a[href]'));
      var images = Array.prototype.slice.call(body.doc.querySelectorAll('img'));
      var keyphrase = focus.value.trim().toLowerCase();
      var seo = [];
      var readability = [];
      var seoText = (seoTitle.value || title.value).trim();
      var metaText = description.value.trim();
      var slugText = slug.value.trim();
      var titleWords = wordCount(seoText);
      var metaWords = wordCount(metaText);
      var count = wordCount(body.text);
      var sentenceList = sentences(body.text);
      var averageSentence = sentenceList.length ? sentenceList.reduce(function (n, item) { return n + wordCount(item); }, 0) / sentenceList.length : 0;
      var lowerBody = body.text.toLowerCase();
      var occurrences = keyphrase ? (lowerBody.split(keyphrase).length - 1) : 0;
      var density = count ? occurrences * wordCount(keyphrase) * 100 / count : 0;
      var internal = links.some(function (a) {
        return a.href && (a.href.indexOf(window.location.origin) === 0 || !/^[a-z][a-z0-9+.-]*:/i.test(a.getAttribute('href')));
      });
      var external = links.some(function (a) { return /^https?:\/\//i.test(a.href) && a.href.indexOf(window.location.origin) !== 0; });
      var noAlt = images.filter(function (image) { return !(image.getAttribute('alt') || '').trim(); }).length;
      var headingLevels = headings.map(function (node) { return Number(node.tagName.slice(1)); });
      var badHeadingOrder = headingLevels.some(function (level, index) { return index > 0 && level > headingLevels[index - 1] + 1; });
      var opening = body.text.slice(0, 900).toLowerCase();
      var transitionWords = /\b(also|although|because|consequently|finally|first|for example|however|in addition|instead|meanwhile|moreover|next|therefore|thus|while)\b/gi;
      var transitionCount = (body.text.match(transitionWords) || []).length;
      var passiveCount = (body.text.match(/\b(?:am|is|are|was|were|be|been|being|has been|have been|had been)\s+[\w-]+(?:ed|en)\b/gi) || []).length;
      var wordList = body.text.match(/[a-zA-Z]+/g) || [];
      var syllableCount = wordList.reduce(function (sum, word) { return sum + syllables(word); }, 0);
      var flesch = count && sentenceList.length ? Math.round(206.835 - 1.015 * (count / sentenceList.length) - 84.6 * (syllableCount / count)) : 0;
      var categorySelect = field('category');
      var categoryId = categorySelect && categorySelect.value;
      var categorySlug = categoryId && categories[categoryId] ? categories[categoryId] : '';
      var previewPath = urlPattern.replace('{slug}', slugText || slugify(title.value)).replace('{category}', categorySlug || 'category');
      var shownCanonical = canonical && canonical.value.trim() ? canonical.value.trim() : siteRoot.replace(/\/$/, '') + previewPath;

      seo.push({ status: keyphrase && seoText.toLowerCase().indexOf(keyphrase) >= 0 ? 'green' : keyphrase ? 'red' : 'orange', message: keyphrase ? 'Focus keyphrase in SEO title' : 'Add a focus keyphrase to enable analysis' });
      seo.push({ status: keyphrase && metaText.toLowerCase().indexOf(keyphrase) >= 0 ? 'green' : keyphrase ? 'red' : 'orange', message: 'Focus keyphrase in meta description' });
      seo.push({ status: keyphrase && slugText.toLowerCase().indexOf(slugify(keyphrase)) >= 0 ? 'green' : keyphrase ? 'red' : 'orange', message: 'Focus keyphrase in URL slug' });
      seo.push({ status: keyphrase && opening.indexOf(keyphrase) >= 0 ? 'green' : keyphrase ? 'red' : 'orange', message: 'Keyphrase in the opening paragraph' });
      seo.push({ status: keyphrase && headingText.toLowerCase().indexOf(keyphrase) >= 0 ? 'green' : keyphrase ? (headings.length ? 'orange' : 'red') : 'orange', message: 'Keyphrase in a relevant subheading' });
      seo.push({ status: count >= 300 ? 'green' : count >= 150 ? 'orange' : 'red', message: 'Content length: ' + count + ' words (aim for at least 300 useful words)' });
      seo.push({ status: titleWords >= 5 && titleWords <= 12 && seoText.length <= 60 ? 'green' : seoText.length <= 70 ? 'orange' : 'red', message: 'SEO title length: ' + seoText.length + ' characters (aim for 30-60)' });
      seo.push({ status: metaText.length >= 120 && metaText.length <= 160 ? 'green' : metaText.length >= 80 && metaText.length <= 180 ? 'orange' : 'red', message: 'Meta description length: ' + metaText.length + ' characters (aim for 120-160)' });
      seo.push({ status: slugText && slugText.length <= 75 && /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(slugText) ? 'green' : 'red', message: slugText && /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(slugText) ? 'URL slug is readable and concise' : 'Use a short, lowercase, hyphen-separated URL slug' });
      seo.push({ status: paragraphs.length && paragraphs.every(function (p) { return wordCount(p) <= 150; }) ? 'green' : paragraphs.length ? 'orange' : 'red', message: 'Paragraph length (split paragraphs longer than 150 words)' });
      seo.push({ status: headings.length && !badHeadingOrder && !body.doc.querySelector('h1') ? 'green' : headings.length ? 'orange' : 'red', message: 'Heading hierarchy (use H2/H3 in body; the post title is H1)' });
      seo.push({ status: noAlt === 0 ? 'green' : 'red', message: noAlt ? noAlt + ' article image(s) need descriptive alt text' : 'Article images have alt text' });
      seo.push({ status: internal ? 'green' : 'orange', message: internal ? 'Internal links are present' : 'Add relevant links to related pages on this site' });
      seo.push({ status: external ? 'green' : 'orange', message: external ? 'External reference link is present' : 'Link to a reputable source when the article makes claims' });
      seo.push({ status: !keyphrase || !occurrences ? 'orange' : density <= 2.5 ? 'green' : 'red', message: keyphrase ? 'Keyphrase use: ' + occurrences + ' occurrence(s), ' + density.toFixed(1) + '% density' : 'Keyphrase usage will be checked when provided' });
      var feature = field('thumbnail');
      var hasFeatured = Boolean((feature && feature.files && feature.files.length) || (feature && feature.parentElement && feature.parentElement.querySelector('a')));
      seo.push({ status: hasFeatured ? 'green' : 'red', message: hasFeatured ? 'Featured image is set' : 'Add a featured image' });
      seo.push({ status: duplicateState.checked ? (duplicateState.title ? 'red' : 'green') : 'orange', message: duplicateState.checked ? (duplicateState.title ? 'SEO title duplicates another published post' : 'No duplicate SEO title found') : 'Duplicate SEO title check is pending/unavailable' });
      seo.push({ status: duplicateState.checked ? (duplicateState.description ? 'red' : 'green') : 'orange', message: duplicateState.checked ? (duplicateState.description ? 'Meta description duplicates another published post' : 'No duplicate meta description found') : 'Duplicate description check is pending/unavailable' });

      readability.push({ status: averageSentence <= 20 ? 'green' : averageSentence <= 25 ? 'orange' : 'red', message: 'Average sentence length: ' + averageSentence.toFixed(1) + ' words (aim for 20 or fewer)' });
      readability.push({ status: paragraphs.length && paragraphs.every(function (p) { return wordCount(p) <= 100; }) ? 'green' : 'orange', message: 'Paragraph length: ' + paragraphs.length + ' paragraph(s); keep paragraphs focused' });
      readability.push({ status: headings.length && !badHeadingOrder ? 'green' : headings.length ? 'orange' : 'red', message: 'Subheading distribution and heading order' });
      readability.push({ status: !count || transitionCount / Math.max(sentenceList.length, 1) >= 0.2 ? 'green' : 'orange', message: 'Transition words: ' + transitionCount + ' detected; use them where they improve flow' });
      readability.push({ status: passiveCount <= Math.max(1, sentenceList.length * 0.1) ? 'green' : 'orange', message: 'Possible passive-voice phrases: ' + passiveCount + ' (heuristic)' });
      readability.push({ status: flesch >= 60 ? 'green' : flesch >= 45 ? 'orange' : 'red', message: 'Flesch reading-ease estimate: ' + flesch + ' (heuristic)' });

      panel.querySelector('[data-preview-site]').textContent = siteName;
      panel.querySelector('[data-preview-url]').textContent = shownCanonical;
      panel.querySelector('[data-preview-title]').textContent = seoText || title.value;
      panel.querySelector('[data-preview-description]').textContent = metaText || 'Suggested description appears as you write.';
      panel.querySelector('[data-social-title]').textContent = (socialTitle && socialTitle.value) || seoText || title.value;
      panel.querySelector('[data-social-description]').textContent = (socialDescription && socialDescription.value) || metaText;
      var socialPreview = panel.querySelector('[data-social-preview]');
      var previewImage = socialImage && socialImage.value ? socialImage.value : '';
      if (!previewImage && feature && feature.files && feature.files.length) previewImage = URL.createObjectURL(feature.files[0]);
      if (!previewImage && feature && feature.parentElement) {
        var existing = feature.parentElement.querySelector('a');
        if (existing) previewImage = existing.href;
      }
      if (previewImage) { socialPreview.src = previewImage; socialPreview.hidden = false; } else { socialPreview.hidden = true; }
      drawChecks(panel.querySelector('[data-seo-checks]'), seo);
      drawChecks(panel.querySelector('[data-readability-checks]'), readability);
      scoreGroup('SEO', seo, panel.querySelector('[data-seo-score]'), panel.querySelector('[data-seo-meter]'));
      scoreGroup('Readability', readability, panel.querySelector('[data-readability-score]'), panel.querySelector('[data-readability-meter]'));
    }

    title.addEventListener('input', function () {
      if (!manuallySet.seo_title) seoTitle.value = title.value;
      if (!manuallySet.slug) slug.value = slugify(title.value);
      if (imageAlt && !manuallySet.featured_image_alt) imageAlt.value = title.value ? title.value + ' featured image' : '';
      update();
    });
    if (excerpt) excerpt.addEventListener('input', function () {
      if (!manuallySet.seo_description && excerpt.value.trim()) description.value = excerpt.value.trim().slice(0, 160);
      update();
    });
    contentInput.addEventListener('input', function () { update(); });
    form.addEventListener('input', function (event) {
      if (event.target === focus || event.target === seoTitle || event.target === description || event.target === slug ||
          event.target === socialTitle || event.target === socialDescription || event.target === socialImage ||
          event.target === canonical || event.target === imageAlt) {
        clearTimeout(duplicateTimer);
        duplicateTimer = setTimeout(checkDuplicates, 450);
      }
      update();
    });
    document.addEventListener('input', function (event) {
      if (event.target && event.target.matches('.ck-editor__editable[contenteditable="true"]')) update();
    });

    if (!seoTitle.value && title.value) seoTitle.value = title.value;
    if (!description.value && excerpt && excerpt.value) description.value = excerpt.value.trim().slice(0, 160);
    if (!slug.value && title.value) slug.value = slugify(title.value);
    if (socialTitle && !socialTitle.value) socialTitle.value = seoTitle.value || title.value;
    if (socialDescription && !socialDescription.value) socialDescription.value = description.value;
    if (imageAlt && !imageAlt.value && title.value) imageAlt.value = title.value + ' featured image';
    checkDuplicates();
    update();
    window.setTimeout(update, 500);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
