// Uses FIT-306's ephemeral Flask account and the production page.
// Change viewport in place so restoring the original width cannot mask lost input.
async (page) => {
    const settle = () => page.evaluate(() => new Promise(resolve =>
        requestAnimationFrame(() => requestAnimationFrame(resolve))));
    const size = async (width, height) => {
        await page.setViewportSize({ width, height });
        await settle();
    };
    const visible = async (selector) => {
        const passes = await page.locator(selector).evaluate(button => {
            const box = button.getBoundingClientRect();
            const target = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
            return button.contains(target) && box.top >= 0 && box.width >= 44 && box.height >= 44
                && box.bottom <= document.getElementById('dock').getBoundingClientRect().top;
        });
        if (!passes) throw Error('Unreachable ' + selector + ' at ' + page.viewportSize().width);
    };

    await page.locator('#btn-start-workout:enabled').waitFor();
    for (const [width, height] of [[466, 678], [382, 580], [951, 669], [669, 951]]) {
        await size(width, height);
        await visible('#btn-start-workout');
        if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)) throw Error('Overflow');
        if (width < 640) continue;
        const gap = await page.locator('#tab-dashboard .view-pane').evaluateAll(panes => {
            const [a, b] = panes.map(el => el.getBoundingClientRect());
            return Math.min(innerWidth / 2 - a.right, b.left - innerWidth / 2);
        });
        if (gap < 16) throw Error('The open dashboard crosses the crease');
    }
    await page.locator('#flex-switch').click();
    await settle();
    const flex = await page.locator('#tab-dashboard .view-pane').evaluateAll(panes => {
        const [a, b] = panes.map(el => el.getBoundingClientRect());
        return a.bottom <= innerHeight / 2 - 14 && b.top >= innerHeight / 2 + 14;
    });
    if (!flex) throw Error('Flex must separate the two scroll areas');
    await visible('#btn-start-workout');
    await size(951, 669);
    if (await page.locator('#flex-switch').getAttribute('aria-checked') !== 'false') throw Error('Stale Flex mode');

    await page.locator('#tab-btn-log').click();
    const text = page.locator('#cardio-notes');
    await text.fill('Keep through rotation');
    await text.evaluate(el => el.setSelectionRange(2, 7));
    for (const dims of [[466, 678], [669, 951], [951, 669], [390, 844]]) {
        await size(...dims);
        if (!await text.evaluate(el => el.value === 'Keep through rotation' && el === document.activeElement
            && el.selectionStart === 2 && el.selectionEnd === 7)) throw Error('Edit lost during resize');
    }
    await page.locator('#more-toggle').click();
    await page.locator('#tab-btn-history').waitFor();
    await page.keyboard.press('Escape');
    if (await page.locator('#more-toggle').getAttribute('aria-expanded') !== 'false') throw Error('More did not close');
    return 'Duo interaction verified';
}
