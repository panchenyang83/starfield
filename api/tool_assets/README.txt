This directory vendors the unmodified browser builds of:

  htmx 2.0.4            https://github.com/bigskysoftware/htmx      Zero-Clause BSD (see htmx.LICENSE)
  Alpine.js 3.17.5       https://github.com/alpinejs/alpine           MIT (see alpine.LICENSE; the bundle also
                                                                    embeds @vue/reactivity 3.5.41, MIT)

They are served only by api.tools (the opt-in /tools/ operations panel) so the
deployment needs no CDN and no Node toolchain.  Replace these files only with
upstream releases and keep the licenses next to them.
