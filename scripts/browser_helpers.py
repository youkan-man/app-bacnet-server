"""Use the real shared connection form; never inject page-specific target fields."""
from playwright.sync_api import expect

def select_target(page,address,instance=None,transport="ipv4",name="試験接続先"):
    page.locator('[data-view="connections"]').click()
    page.locator('#destinationName').fill(name)
    page.locator('#destinationTransport').select_option(transport)
    page.locator('#destinationAddress').fill(address)
    page.locator('#destinationInstance').fill("" if instance is None else str(instance))
    page.locator('#destinationSave').click()
    expect(page.locator('#destinationSave')).to_be_enabled()
    row=page.locator('#destinationRows tr').filter(has_text=name)
    expect(row).to_be_visible()
    row.get_by_role('button',name='使用',exact=True).click()
    expect(page.locator('#contextEndpoint')).to_contain_text(address)
    page.locator('[data-view="devices"]').click()

async def select_target_async(page,address,instance=None,transport="ipv4",name="試験接続先"):
    from playwright.async_api import expect as aexpect
    await page.locator('[data-view="connections"]').click()
    await page.locator('#destinationName').fill(name)
    await page.locator('#destinationTransport').select_option(transport)
    await page.locator('#destinationAddress').fill(address)
    await page.locator('#destinationInstance').fill("" if instance is None else str(instance))
    await page.locator('#destinationSave').click()
    await aexpect(page.locator('#destinationSave')).to_be_enabled()
    row=page.locator('#destinationRows tr').filter(has_text=name)
    await aexpect(row).to_be_visible()
    await row.get_by_role('button',name='使用',exact=True).click()
    await aexpect(page.locator('#contextEndpoint')).to_contain_text(address)
    await page.locator('[data-view="devices"]').click()
